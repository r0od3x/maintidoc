"""Lance le serveur MCP sur le transport stdio.

    python -m maintidoc.mcp_server --user chef-maint --database tickets.db

L'identite est un **argument du serveur**, jamais du client. Un modele capable
de choisir son propre `user_id` contournerait tous les controles d'acces : ce
n'est donc pas une information que l'appelant peut poser.

Rien n'est ecrit sur la sortie standard en dehors du protocole lui-meme — le
transport stdio la reserve aux messages JSON-RPC, et une seule ligne de trace
egaree suffit a rendre la session illisible pour le client. Les traces vont
donc sur la sortie d'erreur.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from maintidoc.config import CORPUS_DIR, get_settings
from maintidoc.mcp_server.approvals import ApprovalSigner
from maintidoc.mcp_server.repository import MaintenanceRepository
from maintidoc.mcp_server.seed import seed
from maintidoc.mcp_server.server import build_mcp_server
from maintidoc.mcp_server.service import MaintenanceService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser("maintidoc.mcp_server")
    parser.add_argument("--user", required=True, help="Identite de la session")
    # Defaut explicite, aligne sur `agent/cli.py`, `evaluation/cli.py` et
    # `api/wiring.py`. Il valait `None` : `MaintenanceRepository` le
    # transformait en `str(None)`, ouvrait un fichier nomme « None » et
    # servait une base vide. Chaque appel d'outil repondait alors
    # « Equipement inconnu ou acces non autorise » — un refus de securite
    # parfaitement credible, pour une base qui ne contenait rien.
    parser.add_argument(
        "--database",
        type=Path,
        default=CORPUS_DIR / "derived" / "maintenance.sqlite3",
        help="Base de maintenance (defaut : %(default)s)",
    )
    parser.add_argument("--seed", action="store_true", help="Semer la base")
    return parser


async def _serve(server) -> None:
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream, write_stream, server.create_initialization_options()
        )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()

    repository = MaintenanceRepository(args.database)
    if args.seed:
        seed(repository)

    secret = settings.jwt_secret.get_secret_value() or "secret-de-developpement"
    service = MaintenanceService(
        repository,
        ApprovalSigner(secret, ttl_seconds=settings.approval_token_ttl_seconds),
    )
    server = build_mcp_server(service, user_id=args.user)

    print(f"[maintidoc] serveur MCP, session {args.user}", file=sys.stderr)
    try:
        asyncio.run(_serve(server))
    except KeyboardInterrupt:
        pass
    finally:
        repository.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
