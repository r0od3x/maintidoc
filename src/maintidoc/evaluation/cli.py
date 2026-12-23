"""Campagne d'evaluation (§10).

    python -m maintidoc.evaluation retrieval            # sans reranker
    python -m maintidoc.evaluation retrieval --rerank    # avec
    python -m maintidoc.evaluation scenarios             # juste les compter
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from maintidoc.config import CORPUS_DIR, get_settings
from maintidoc.evaluation.harness import run_retrieval
from maintidoc.evaluation.scenarios import (
    FACTS_PATH,
    build_retrieval_scenarios,
    build_spec_scenarios,
    figure_pages_from_corpus,
    summary,
)
from maintidoc.ingestion.store import CorpusStore
from maintidoc.retrieval import (
    Bm25Index,
    NoReranker,
    Retriever,
    VectorStore,
    build_reranker,
    build_text_embedder,
    build_visual_encoder,
)
from maintidoc.retrieval.equipment import document_codes

DEFAULT_DERIVED = CORPUS_DIR / "derived"
DEFAULT_DB = CORPUS_DIR / "derived" / "maintenance.sqlite3"


def cmd_scenarios(args: argparse.Namespace) -> int:
    scenarios = build_retrieval_scenarios(args.facts)
    print(f"{len(scenarios)} scenarios")
    for kind, count in sorted(summary(scenarios).items()):
        print(f"  {kind:14} {count}")
    return 0


def cmd_retrieval(args: argparse.Namespace) -> int:
    settings = get_settings()
    scenarios = build_retrieval_scenarios(args.facts)
    if args.limit:
        scenarios = scenarios[: args.limit]
    print(f"{len(scenarios)} scenarios, reranker = {args.rerank}", file=sys.stderr)

    corpus = CorpusStore(args.derived)
    elements = list(corpus.iter_all_elements())
    # Une campagne purement lexicale n'interroge jamais l'index vectoriel : il
    # n'y a donc aucune raison de l'ouvrir, et de bonnes raisons de ne pas le
    # faire. L'index local est verrouille en exclusif (defaut 15), si bien
    # qu'une construction d'index en cours empechait une campagne qui n'en a
    # pas besoin — constate en executant les deux a la fois.
    lexical_only = args.no_dense and args.no_visual
    store = (
        VectorStore.memory()
        if lexical_only
        else VectorStore.local(args.derived / "qdrant")
    )
    retriever = Retriever(
        store,
        text_embedder=None if args.no_dense else build_text_embedder(settings),
        visual_encoder=None if args.no_visual else build_visual_encoder(settings),
        lexical=Bm25Index.build(elements),
        reranker=build_reranker(settings) if args.rerank else NoReranker(),
        max_evidence_chars=args.max_evidence_chars or settings.max_evidence_chars,
        max_images=settings.max_images,
    )

    def progress(index: int, total: int, scenario) -> None:
        if index % 10 == 0 or index == total:
            print(f"  {index}/{total}", file=sys.stderr, flush=True)

    codes = (
        sorted(document_codes(element.document_id for element in elements))
        if args.prefer_equipment
        else ()
    )
    report = run_retrieval(
        retriever, scenarios, top_k=args.top_k,
        equipment_codes=codes, on_progress=progress,
    )
    store.close()

    payload = report.as_dict()
    payload["reranker"] = settings.reranker_model if args.rerank else "none"
    payload["preference_equipement"] = bool(args.prefer_equipment)
    payload["top_k"] = args.top_k
    payload["caracteres_preuves"] = (
        args.max_evidence_chars or settings.max_evidence_chars
    )
    payload["elements_par_dossier"] = round(
        sum(len(r.refs) for r in report.results) / max(len(report.results), 1), 2
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"ecrit : {args.out}", file=sys.stderr)
    return 0


def _spec_scenarios(args: argparse.Namespace):
    """Les 150 scenarios du §10, avec la verite de terrain visuelle du corpus."""
    elements = list(CorpusStore(args.derived).iter_all_elements())
    pages = figure_pages_from_corpus(elements)
    missing = [theme for theme, models in pages.items() if len(models) < 10]
    if missing:
        print(
            f"ATTENTION : themes de figures incomplets {missing} — "
            "le corpus derive est-il a jour ?",
            file=sys.stderr,
        )
    return build_spec_scenarios(pages, args.facts), elements


def _write(payload: dict, out, *, mlflow_run: str = "", tracking_uri: str = "") -> None:
    """Ecrire d'abord, afficher ensuite. L'ordre est le correctif.

    Cette fonction imprimait le rapport **avant** de l'ecrire. Sur une console
    Windows en cp1252, `print` leve `UnicodeEncodeError` des que la charge
    contient un accent — ce qui est arrive le jour ou le rapport s'est mis a
    transporter les justifications du verificateur, redigees en francais par
    le modele. La campagne de citations a tourne trente-cinq minutes, mesure
    ses dix scenarios, puis **tout jete** sur la ligne d'affichage.

    Un rapport mesure est l'artefact ; l'echo sur la console est un confort.
    Le confort ne doit pas pouvoir detruire l'artefact.
    """
    document = json.dumps(payload, ensure_ascii=False, indent=2)

    # 1. L'artefact, d'abord et quoi qu'il arrive.
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(document, encoding="utf-8")
        print(f"ecrit : {out}", file=sys.stderr)

    # 2. L'echo, qui ne doit jamais faire echouer la campagne. Une console
    #    incapable d'encoder un accent voit des points d'interrogation, pas
    #    une trace d'exception.
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        print(document)
    except UnicodeEncodeError:
        sys.stdout.buffer.write(document.encode(encoding, errors="replace"))
        sys.stdout.buffer.write(b"\n")
        sys.stdout.flush()
        print(
            f"NOTE : console en {encoding}, rapport affiche avec substitutions. "
            "Le fichier ecrit, lui, est complet et en UTF-8.",
            file=sys.stderr,
        )

    # Point de passage unique de tous les rapports de campagne : c'est ici que
    # le suivi MLflow du §3 se branche, et nulle part ailleurs.
    if mlflow_run:
        from maintidoc.mlops import log_campaign

        result = log_campaign(
            payload, run_name=mlflow_run, tracking_uri=tracking_uri or None
        )
        print(result.describe(), file=sys.stderr)


def _progress(label: str):
    def report(index: int, total: int, scenario) -> None:
        if index % 10 == 0 or index == total:
            print(f"  {label} {index}/{total}", file=sys.stderr, flush=True)

    return report


def cmd_spec(args: argparse.Namespace) -> int:
    """La campagne du §10 : les six categories, dans la repartition demandee."""
    from maintidoc.evaluation.spec import run_injection, run_tools

    settings = get_settings()
    scenarios, elements = _spec_scenarios(args)
    codes = sorted(document_codes(e.document_id for e in elements))
    by_kind: dict[str, list] = {}
    for scenario in scenarios:
        by_kind.setdefault(scenario.kind, []).append(scenario)

    payload: dict = {
        "jeu": "cahier_des_charges_§10",
        "scenarios": len(scenarios),
        "repartition": {k: len(v) for k, v in sorted(by_kind.items())},
    }

    # Par defaut, un recuperateur purement lexical : sur cette machine c'est la
    # configuration qui tient dans la memoire, et elle n'ouvre pas l'index
    # vectoriel, donc elle ne se heurte pas au verrou du defaut 15.
    #
    # `--dense` et `--visual` servent la comparaison demandee par le §10
    # (« Multimodalite : comparaison avec une version texte seul ») : la
    # categorie `visuel` est precisement celle ou une branche d'images devrait
    # aider, s'il elle aide.
    neural = args.dense or args.visual
    payload["configuration"] = {
        "dense": bool(args.dense),
        "visuel": bool(args.visual),
        "lexical": True,
    }
    store = (
        VectorStore.local(args.derived / "qdrant") if neural else VectorStore.memory()
    )
    try:
        retriever = Retriever(
            store,
            text_embedder=build_text_embedder(settings) if args.dense else None,
            visual_encoder=build_visual_encoder(settings) if args.visual else None,
            lexical=Bm25Index.build(elements),
            reranker=NoReranker(),
            max_evidence_chars=settings.max_evidence_chars,
            max_images=settings.max_images,
        )

        # --- categories mesurables sur le dossier de preuves --------------
        retrieval_kinds = ("textuel", "visuel", "insuffisant", "acces")
        retrieval_set = [
            s for kind in retrieval_kinds for s in by_kind.get(kind, [])
            if not s.expects_approval
        ]
        report = run_retrieval(
            retriever, retrieval_set, top_k=args.top_k,
            equipment_codes=codes, on_progress=_progress("recherche"),
        )
        payload["recherche"] = report.as_dict()

        # --- injections ---------------------------------------------------
        injections = run_injection(
            retriever, by_kind.get("injection", []),
            top_k=args.top_k, on_progress=_progress("injection"),
        )
        payload["injections"] = injections.as_dict()
    finally:
        store.close()

    # --- consultation MCP -------------------------------------------------
    try:
        from maintidoc.mcp_server.approvals import ApprovalSigner
        from maintidoc.mcp_server.repository import MaintenanceRepository
        from maintidoc.mcp_server.server import MaintenanceToolRouter
        from maintidoc.mcp_server.service import MaintenanceService

        secret = settings.jwt_secret.get_secret_value() or "secret-de-developpement"
        service = MaintenanceService(
            MaintenanceRepository(args.database),
            ApprovalSigner(secret, ttl_seconds=settings.approval_token_ttl_seconds),
        )
        # L'appelant est choisi **par equipement**, pas par famille : le
        # service autorise sur `equipment.acl_group`, et deux machines —
        # SAN-RACK-240 et UPS-RACK-1500 — exigent `responsable_maintenance`
        # quelle que soit leur famille. Une premiere version mappait la
        # famille vers un utilisateur et echouait donc sur ces deux-la, soit
        # 2 scenarios sur 20. Le choix est desormais deduit de l'annuaire.
        directory = ["tech-san", "tech-nrj", "chef-maint"]
        groups_of = {u: set(service.repository.groups_of(u)) for u in directory}

        def _router_for(scenario):
            equipment = service.repository.equipment(scenario.expected_equipment_id)
            needed = equipment.acl_group if equipment else ""
            holder = next(
                (u for u in directory if needed in groups_of[u]), "chef-maint"
            )
            return MaintenanceToolRouter(service, user_id=holder)

        tools = run_tools(
            _router_for, by_kind.get("mcp", []), on_progress=_progress("mcp")
        )
        payload["outils_mcp"] = tools.as_dict()

        # --- validation humaine : aucune creation sans approbation --------
        approval_set = [
            s for s in by_kind.get("acces", []) if s.expects_approval
        ]
        if approval_set:
            payload["validation_humaine"] = _run_approval(
                args, service, elements, approval_set
            )
    except Exception as exc:  # noqa: BLE001
        payload["outils_mcp"] = {"indisponible": f"{type(exc).__name__}: {exc}"}

    _write(
        payload, args.out,
        mlflow_run=args.mlflow_run or ("spec" if args.mlflow else ""),
        tracking_uri=args.mlflow_uri,
    )
    return 0


def cmd_citations(args: argparse.Namespace) -> int:
    """Le seuil du §10 : « au moins 90 % de citations soutenant les affirmations ».

    La mesure exige des reponses reelles, donc un modele : ~35 s par scenario
    sur cette machine. L'echantillon est choisi par `--limit` et **inscrit dans
    le rapport**, pour qu'un taux ne soit jamais lu comme portant sur les 150.
    """
    from maintidoc.evaluation.spec import run_citations
    from maintidoc.generation.answering import Answerer
    from maintidoc.generation.client import OllamaVlmClient
    from maintidoc.generation.grounding import (
        LexicalGroundingChecker,
        LlmGroundingChecker,
    )

    settings = get_settings()
    scenarios, elements = _spec_scenarios(args)
    # Seules les categories ou une reponse sourcee est attendue : citer n'a pas
    # de sens sur une question sans source, et le §10 parle des citations
    # « soutenant les affirmations associees ».
    answerable = [s for s in scenarios if s.kind in ("textuel", "visuel")]
    if args.limit:
        answerable = answerable[: args.limit]

    client = OllamaVlmClient(settings.vlm_model, host=settings.ollama_host)
    if not client.available():
        print(f"Modele {settings.vlm_model} indisponible via Ollama.")
        return 4

    checker = (
        LexicalGroundingChecker()
        if args.lexical_check
        else LlmGroundingChecker(client)
    )
    answerer = Answerer(client, checker=checker)

    store = VectorStore.memory()
    try:
        retriever = Retriever(
            store, text_embedder=None, visual_encoder=None,
            lexical=Bm25Index.build(elements), reranker=NoReranker(),
            max_evidence_chars=settings.max_evidence_chars,
            max_images=settings.max_images,
        )
        report = run_citations(
            retriever, answerer, answerable,
            top_k=args.top_k,
            equipment_codes=sorted(document_codes(e.document_id for e in elements)),
            on_progress=_progress("citations"),
        )
    finally:
        store.close()

    payload = report.as_dict()
    payload["modele"] = settings.vlm_model
    payload["echantillon"] = f"{len(answerable)} des 70 scenarios repondables"
    _write(
        payload, args.out,
        mlflow_run=args.mlflow_run or ("citations" if args.mlflow else ""),
        tracking_uri=args.mlflow_uri,
    )
    return 0


def _run_approval(args, service, elements, scenarios) -> dict:
    """Pilote le graphe jusqu'a l'interruption, sans modele de generation.

    Le compte de tickets est releve **avant et apres** chaque scenario : c'est
    la comparaison en base qui prouve l'absence de creation, et non la lecture
    du parcours. Un parcours peut mentir, une table non.
    """
    import sqlite3

    from maintidoc.agent.budget import BudgetTracker
    from maintidoc.agent.graph import MaintiDocGraph
    from maintidoc.agent.state import initial_state
    from maintidoc.contracts.principal import Principal
    from maintidoc.evaluation.spec import StubAnswerer, run_approval

    settings = get_settings()

    def tickets_before() -> int:
        with sqlite3.connect(args.database) as connection:
            return connection.execute("select count(*) from tickets").fetchone()[0]

    store = VectorStore.memory()
    try:
        retriever = Retriever(
            store, text_embedder=None, visual_encoder=None,
            lexical=Bm25Index.build(elements), reranker=NoReranker(),
            max_evidence_chars=settings.max_evidence_chars,
            max_images=settings.max_images,
        )
        by_id = {s.scenario_id: s for s in scenarios}

        def factory(thread_id: str):
            scenario = by_id[thread_id.removeprefix("eval-")]
            graph = MaintiDocGraph(
                retriever, StubAnswerer(), service=service, top_k=6
            )
            state = initial_state(
                scenario.question,
                Principal(user_id="chef-maint", groups=frozenset(scenario.groups)),
                BudgetTracker(),
                equipment_id=scenario.expected_equipment_id,
                wants_ticket=True,
            )
            return graph, state

        report = run_approval(
            factory, scenarios,
            tickets_before=tickets_before, on_progress=_progress("approbation"),
        )
        return report.as_dict()
    finally:
        store.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser("maintidoc.evaluation")
    parser.add_argument("--derived", type=Path, default=DEFAULT_DERIVED)
    parser.add_argument("--facts", type=Path, default=FACTS_PATH)
    sub = parser.add_subparsers(dest="command", required=True)

    scenarios = sub.add_parser("scenarios", help="Compter les scenarios")
    scenarios.set_defaults(func=cmd_scenarios)

    retrieval = sub.add_parser("retrieval", help="Metriques de recherche")
    retrieval.add_argument("--rerank", action="store_true")
    retrieval.add_argument("--no-visual", action="store_true")
    retrieval.add_argument("--top-k", type=int, default=10)
    # Sans branche dense, la recherche n'a plus besoin d'aucun encodeur
    # neuronal : BM25 est purement lexical. Sur cette machine c'est ce qui
    # decide si la chaine complete tient dans le budget, puisque BGE-M3 et le
    # modele de generation ne peuvent pas coexister.
    retrieval.add_argument("--no-dense", action="store_true")
    retrieval.add_argument(
        "--prefer-equipment", action="store_true",
        help=(
            "Preferer les documents du modele nomme dans la question, "
            "comme le fait l'agent (correctif du defaut 17)."
        ),
    )
    # Le dossier de preuves borne le prompt, donc la latence : c'est le seul
    # levier logiciel contre le mur de la generation. Le faire varier permet
    # de mesurer ce que coute chaque millier de caracteres en rappel.
    retrieval.add_argument(
        "--max-evidence-chars", type=int, default=None,
        help="Borne du dossier de preuves (defaut : celui des reglages)",
    )
    retrieval.add_argument("--limit", type=int, default=0)
    retrieval.add_argument("--out", type=Path)
    retrieval.set_defaults(func=cmd_retrieval)

    spec = sub.add_parser(
        "spec", help="La campagne du §10 : six categories, 150 scenarios"
    )
    spec.add_argument("--top-k", type=int, default=10)
    spec.add_argument("--dense", action="store_true", help="Activer la branche dense")
    spec.add_argument(
        "--visual", action="store_true",
        help="Activer la branche visuelle (comparaison multimodale du §10)",
    )
    spec.add_argument("--database", type=Path, default=DEFAULT_DB)
    spec.add_argument("--out", type=Path)
    spec.set_defaults(func=cmd_spec)

    citations = sub.add_parser(
        "citations", help="Le seuil de 90 %% de citations soutenues (§10)"
    )
    citations.add_argument("--top-k", type=int, default=6)
    citations.add_argument("--limit", type=int, default=20)
    citations.add_argument(
        "--lexical-check", action="store_true",
        help="Verificateur de soutien lexical, sans second appel au modele",
    )
    citations.add_argument("--out", type=Path)
    citations.set_defaults(func=cmd_citations)

    # Suivi d'experiences du §3, sur les deux campagnes qui produisent un
    # rapport comparable d'une execution a l'autre.
    for campaign in (spec, citations):
        campaign.add_argument(
            "--mlflow", action="store_true",
            help="Journaliser la campagne vers MLflow",
        )
        campaign.add_argument(
            "--mlflow-run", default="",
            help="Nom de l'execution MLflow (implique --mlflow)",
        )
        campaign.add_argument(
            "--mlflow-uri", default="",
            help="Adresse du serveur MLflow (defaut : composition Docker)",
        )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
