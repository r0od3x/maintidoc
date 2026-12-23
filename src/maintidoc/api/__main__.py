"""Lancement du serveur : `python -m maintidoc.api`.

Par defaut sans branche dense et sans generation, comme partout ailleurs sur
cette machine : charger BGE-M3 a cote du modele de generation est la cause
mesuree du SIGSEGV de la phase 8. `--generation` l'active quand le poste le
permet.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="maintidoc.api", description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--derived", type=Path, default=Path("corpus/derived"))
    parser.add_argument("--database", type=Path)
    parser.add_argument("--dense", action="store_true", help="Activer BGE-M3")
    parser.add_argument(
        "--generation", action="store_true",
        help="Activer la chaine complete (lent : 33 a 110 s par question)",
    )
    args = parser.parse_args(argv)

    try:
        import uvicorn
    except ImportError:
        print("uvicorn absent : installer l'extra `api`.")
        return 4

    from maintidoc.api.wiring import build_api

    app = build_api(
        derived=args.derived, database=args.database,
        dense=args.dense, generation=args.generation,
    )
    print(f"Documentation interactive : http://{args.host}:{args.port}/docs")
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
