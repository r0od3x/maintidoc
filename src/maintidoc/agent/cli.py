"""Run the agent end to end, including the human approval step.

    uv run python -m maintidoc.agent ask "Que signifie le voyant orange ... ?" \
        --equipment SAN-LAB-2000 --ticket

The approval prompt is answered on the terminal. The run genuinely stops at
that point: nothing is created until a decision is given.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from maintidoc.agent.budget import BudgetTracker
from maintidoc.agent.checkpointing import build_checkpointer
from maintidoc.agent.graph import MaintiDocGraph
from maintidoc.agent.metering import meter
from maintidoc.agent.state import initial_state
from maintidoc.config import CORPUS_DIR, get_settings
from maintidoc.contracts import Principal
from maintidoc.generation.answering import Answerer
from maintidoc.generation.client import GenerationError, OllamaVlmClient
from maintidoc.generation.grounding import LexicalGroundingChecker, LlmGroundingChecker
from maintidoc.ingestion.store import CorpusStore
from maintidoc.mcp_server import (
    ApprovalSigner,
    MaintenanceRepository,
    MaintenanceService,
    seed,
)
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
from maintidoc.security.audit import AuditEvent, AuditLog
from maintidoc.security.audit import configure as configure_audit
from maintidoc.security.identity import IdentityError, TokenIssuer, resolve_principal

DEFAULT_DERIVED = CORPUS_DIR / "derived"
DEFAULT_DB = CORPUS_DIR / "derived" / "maintenance.sqlite3"


def _service(args: argparse.Namespace) -> MaintenanceService:
    settings = get_settings()
    repository = MaintenanceRepository(args.database)
    if args.seed:
        seed(repository)
    secret = settings.jwt_secret.get_secret_value() or "secret-de-developpement"
    return MaintenanceService(
        repository,
        ApprovalSigner(secret, ttl_seconds=settings.approval_token_ttl_seconds),
    )


def _principal(args: argparse.Namespace, audit: AuditLog) -> Principal:
    """Etablit l'identite. Par jeton si un jeton est fourni, sinon declaree.

    Les deux chemins ne se valent pas et le journal le dit. Avec `--token`,
    l'identite est verifiee et les groupes viennent de l'annuaire du serveur.
    Sans jeton, l'appelant declare ses propres droits : c'est le defaut que
    cette phase corrige, conserve uniquement pour que les demonstrations hors
    fournisseur restent possibles, et trace comme tel a chaque execution.
    """
    if args.token:
        settings = get_settings()
        secret = settings.jwt_secret.get_secret_value()
        if not secret:
            raise IdentityError(
                "MAINTIDOC_JWT_SECRET absent : impossible de verifier un jeton"
            )
        repository = MaintenanceRepository(args.database)
        try:
            principal = resolve_principal(
                args.token,
                issuer=TokenIssuer(secret),
                directory=repository,
            )
            audit.write(
                AuditEvent.IDENTITY_VERIFIED,
                user_id=principal.user_id,
                groups=sorted(principal.groups),
                reason="Jeton verifie, groupes lus dans l'annuaire",
            )
            return principal
        finally:
            repository.close()

    principal = Principal(
        user_id=args.user, groups=frozenset(args.groups or ())
    )
    audit.write(
        AuditEvent.IDENTITY_SELF_ASSERTED,
        user_id=principal.user_id,
        allowed=True,
        reason="Identite declaree par l'appelant, non verifiee",
        groups=sorted(principal.groups),
    )
    print(
        "ATTENTION : identite declaree par l'appelant (--groups). "
        "Utiliser --token pour une identite verifiee.",
        file=sys.stderr,
    )
    return principal


def cmd_ask(args: argparse.Namespace) -> int:
    settings = get_settings()
    corpus = CorpusStore(args.derived)
    elements = list(corpus.iter_all_elements())
    if not elements:
        print("Corpus derive vide : lancer `python -m maintidoc.ingestion ingest`.")
        return 1

    try:
        text_embedder = None if args.no_dense else build_text_embedder(settings)
        visual_encoder = None if args.no_visual else build_visual_encoder(settings)
        reranker = NoReranker() if args.no_rerank else build_reranker(settings)
    except (MemoryError, OSError) as exc:
        print(f"Memoire insuffisante ({type(exc).__name__}). Essayer --no-dense --no-visual.")
        return 3

    client = OllamaVlmClient(settings.vlm_model, host=settings.ollama_host)
    if not client.available():
        print(f"Modele {settings.vlm_model} indisponible via Ollama.")
        print("Verifier avec : python -m maintidoc.generation check")
        return 4

    store = VectorStore.local(args.derived / "qdrant")
    retriever = Retriever(
        store,
        text_embedder=text_embedder,
        visual_encoder=visual_encoder,
        lexical=Bm25Index.build(elements),
        reranker=reranker,
        max_evidence_chars=settings.max_evidence_chars,
        max_images=settings.max_images,
    )
    configure_audit()
    audit = AuditLog()
    try:
        principal = _principal(args, audit)
    except IdentityError as exc:
        audit.access_denied(user_id=args.user or "?", reason=str(exc))
        print(f"Identite refusee : {exc}")
        return 5
    audit.write(
        AuditEvent.QUESTION_RECEIVED,
        user_id=principal.user_id,
        equipment_id=args.equipment,
        question_length=len(args.question),
        groups=sorted(principal.groups),
    )

    # Prechauffage : juste en principe, fatal en pratique sur cette machine.
    #
    # Charger le modele avant d'armer le chronometre sort la mise en service
    # du budget : charger un modele n'est pas traiter une question. Mesure
    # faite, pourtant, le prechauffage tue le processus — pour les DEUX
    # modeles, 3B compris, ce qui contredit l'estimation « 3,2 + 2,5 Go
    # tiennent » :
    #
    #   7B precharge  -> OpenBLAS error: Memory allocation still failed
    #   3B precharge  -> charge en 2,5 s, puis SIGSEGV pendant la recherche
    #
    # La limite de validation de 19,8 Go ne tient aucun modele resident a cote
    # de l'inference BGE-M3. Le seul ordre viable reste : chercher (BGE-M3
    # seul), rendre BGE-M3, puis charger le modele — et le chargement tombe
    # donc forcement dans le budget. A reessayer apres le redemarrage qui
    # active les 16 Go du disque D.
    if args.warmup:
        try:
            seconds = client.warmup()
            print(f"Modele charge en {seconds:.1f} s (hors budget).", file=sys.stderr)
        except GenerationError as exc:
            print(f"Prechauffage echoue : {exc}", file=sys.stderr)

    # The budget is built before the client, because the client is wrapped in
    # it: a model call that does not pass through the tracker is not counted,
    # and the grounding checker makes one call per citation.
    budget = BudgetTracker.from_settings(settings)
    metered = meter(client, budget)
    answerer = Answerer(
        metered,
        checker=(
            LexicalGroundingChecker()
            if args.lexical_check
            else LlmGroundingChecker(metered)
        ),
        content=corpus.content,
    )
    checkpointing = build_checkpointer(args.derived / "checkpoints.sqlite3")
    if not checkpointing.durable:
        print(f"ATTENTION : {checkpointing.reason}", file=sys.stderr)
    graph = MaintiDocGraph(
        retriever, answerer, service=_service(args),
        release_encoders=not args.keep_encoders,
        checkpointer=checkpointing.saver,
        # Les codes sont deduits du corpus effectivement indexe, pas d'une
        # liste ecrite a la main : ajouter un equipement au corpus suffit.
        equipment_codes=document_codes(element.document_id for element in elements),
    )

    state = initial_state(
        args.question,
        principal,
        budget,
        equipment_id=args.equipment,
        wants_ticket=args.ticket,
    )
    result = graph.run(state, thread_id=args.thread)

    pending = graph.pending_approval(thread_id=args.thread)
    if pending is not None:
        print("\n--- VALIDATION HUMAINE REQUISE ---")
        print(json.dumps(pending["ticket"], ensure_ascii=False, indent=2))
        # Defaut 10, seconde moitie : demander la decision par `input()` dans
        # le meme processus rendait l'interruption decorative. L'etat etait
        # persiste, puis immediatement repris, donc rien ne prouvait qu'une
        # approbation en attente survivait a quoi que ce soit. `--differer`
        # rend la main : la decision arrive par `approve`, dans un AUTRE
        # processus, ce qui est le cas reel — le technicien part demander un
        # avis.
        if args.differer or not sys.stdin.isatty():
            print(
                "\nDecision differee. Reprendre avec :\n"
                f"  python -m maintidoc.agent approve --thread {args.thread} --oui",
            )
            store.close()
            _report(result)
            return 0
        answer = input("Creer ce ticket ? [o/N] ").strip().lower()
        result = graph.resume(
            {"approved": answer in {"o", "oui", "y", "yes"}}, thread_id=args.thread
        )

    store.close()
    _report(result)
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    """Trancher une approbation laissee en attente par un autre processus.

    Preuve structurelle du §13.3 : aucun ticket n'existe avant cet appel. Le
    graphe est reconstruit a vide — sans recherche, sans modele — et reprend
    uniquement a partir de l'etat persiste par le point de reprise.
    """
    checkpointing = build_checkpointer(args.derived / "checkpoints.sqlite3")
    if not checkpointing.durable:
        print(f"Reprise impossible : {checkpointing.reason}")
        return 6

    graph = MaintiDocGraph(
        _NoRetriever(), None, service=_service(args),  # type: ignore[arg-type]
        checkpointer=checkpointing.saver,
    )
    pending = graph.pending_approval(thread_id=args.thread)
    if pending is None:
        print(f"Aucune approbation en attente sur le fil {args.thread!r}.")
        return 1

    print("--- APPROBATION EN ATTENTE, RELUE DEPUIS LE DISQUE ---")
    print(json.dumps(pending["ticket"], ensure_ascii=False, indent=2))
    result = graph.resume({"approved": args.oui}, thread_id=args.thread)
    _report(result)
    return 0


class _NoRetriever:
    """Place tenante : `approve` ne cherche rien, il tranche.

    Reconstruire le graphe sans recherche ni modele est volontaire. Si la
    reprise exigeait l'un ou l'autre, c'est que l'etat ne serait pas
    reellement persiste.
    """

    def retrieve(self, *args, **kwargs):  # pragma: no cover - jamais appele
        raise AssertionError("approve ne doit rien rechercher")


def _report(result: dict) -> None:
    answer = result.get("answer")
    if answer is not None:
        print(f"\nStatut : {answer.status.value}")
        print(f"\n{answer.answer}\n")
        for citation in answer.citations:
            print(f"  source : {citation.ref}")
        for uncertainty in answer.uncertainties:
            print(f"  incertitude : {uncertainty}")

    outcome = result.get("outcome") or {}
    print(f"\nIssue : {outcome.get('status', 'inconnue')} {outcome.get('detail', '')}")
    if result.get("ticket_id"):
        print(f"Ticket cree : {result['ticket_id']}")
    for warning in result.get("warnings", []):
        print(f"Avertissement : {warning}")
    budget = result.get("budget")
    if budget is not None:
        print(f"Budgets : {budget.snapshot()}")
    print(f"Parcours : {' -> '.join(result.get('trace', []))}")


def cmd_agents(args: argparse.Namespace) -> int:
    """Les trois agents, leur role et leurs outils — sans charger aucun modele."""
    graph = MaintiDocGraph(
        _NoRetriever(), None, service=_service(args),  # type: ignore[arg-type]
    )
    for numero, fiche in enumerate(graph.describe_agents(), start=1):
        print(f"{numero}. {fiche['agent']}")
        print(f"   role   : {fiche['role']}")
        print(f"   outils : {', '.join(fiche['outils']) or 'aucun'}")
    if args.mermaid:
        print()
        print(graph.graph.get_graph(xray=True).draw_mermaid())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="maintidoc.agent", description=__doc__)
    parser.add_argument("--derived", type=Path, default=DEFAULT_DERIVED)
    parser.add_argument("--database", type=Path, default=DEFAULT_DB)
    subparsers = parser.add_subparsers(dest="command", required=True)

    ask = subparsers.add_parser("ask", help="Poser une question au workflow complet")
    ask.add_argument("question")
    ask.add_argument("--user", default="tech-san")
    ask.add_argument(
        "--token",
        help="Jeton de session (python -m maintidoc.security token --user X). "
             "Identite verifiee et groupes lus dans l'annuaire du serveur.",
    )
    ask.add_argument("--groups", nargs="*", default=["maintenance", "maintenance_san"])
    ask.add_argument("--equipment", help="Identifiant d'equipement pour l'historique MCP")
    ask.add_argument("--ticket", action="store_true", help="Preparer un ticket")
    ask.add_argument("--thread", default="cli")
    ask.add_argument("--seed", action="store_true", help="Semer la base de maintenance")
    ask.add_argument("--no-dense", action="store_true")
    ask.add_argument("--no-visual", action="store_true")
    ask.add_argument("--no-rerank", action="store_true")
    ask.add_argument("--lexical-check", action="store_true")
    ask.add_argument(
        "--warmup", action="store_true",
        help=(
            "Precharger le modele hors budget. A COMBINER AVEC --no-dense : "
            "un modele resident empeche BGE-M3 d'allouer pendant la "
            "recherche et tue le processus (3B comme 7B). Sans la branche "
            "dense, BGE-M3 n'est jamais charge et le prechauffage fonctionne "
            "— c'est ce qui rend la chaine complete possible ici : 67,5 s de "
            "chargement sortis du budget, puis 33 a 39 s de traitement."
        ),
    )
    ask.add_argument(
        "--keep-encoders", action="store_true",
        help=(
            "Garder BGE-M3 en memoire pendant la generation. Par defaut les "
            "encodeurs sont rendus avant de composer : la recherche est finie "
            "et sur 4 Go de VRAM leur coexistence avec le modele fait mourir "
            "le processus."
        ),
    )
    ask.add_argument(
        "--differer", action="store_true",
        help=(
            "Ne pas demander la decision ici : laisser l'approbation en "
            "attente et rendre la main. La trancher avec `approve`, dans un "
            "autre processus (§13.3)."
        ),
    )
    ask.set_defaults(func=cmd_ask)

    approve = subparsers.add_parser(
        "approve",
        help="Trancher une approbation laissee en attente par `ask --differer`",
    )
    approve.add_argument("--thread", default="cli")
    approve.add_argument(
        "--oui", action="store_true", help="Approuver. Sans ce drapeau, refuser."
    )
    # `approve` ne seme jamais la base : il tranche une decision deja prise
    # ailleurs. Le defaut explicite evite que `_service` lise un attribut que
    # seul `ask` definit.
    approve.set_defaults(func=cmd_approve, seed=False)

    agents = subparsers.add_parser(
        "agents", help="Lister les trois agents, leur role et leurs outils"
    )
    agents.add_argument(
        "--mermaid", action="store_true",
        help="Imprimer aussi le graphe complet, sous-graphes deplies (Mermaid)",
    )
    agents.set_defaults(func=cmd_agents, seed=False)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
