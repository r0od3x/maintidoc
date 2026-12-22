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
from maintidoc.evaluation.scenarios import FACTS_PATH, build_scenarios, summary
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

DEFAULT_DERIVED = CORPUS_DIR / "derived"


def cmd_scenarios(args: argparse.Namespace) -> int:
    scenarios = build_scenarios(args.facts)
    print(f"{len(scenarios)} scenarios")
    for kind, count in sorted(summary(scenarios).items()):
        print(f"  {kind:14} {count}")
    return 0


def cmd_retrieval(args: argparse.Namespace) -> int:
    settings = get_settings()
    scenarios = build_scenarios(args.facts)
    if args.limit:
        scenarios = scenarios[: args.limit]
    print(f"{len(scenarios)} scenarios, reranker = {args.rerank}", file=sys.stderr)

    corpus = CorpusStore(args.derived)
    elements = list(corpus.iter_all_elements())
    store = VectorStore.local(args.derived / "qdrant")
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

    report = run_retrieval(
        retriever, scenarios, top_k=args.top_k, on_progress=progress
    )
    store.close()

    payload = report.as_dict()
    payload["reranker"] = settings.reranker_model if args.rerank else "none"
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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
