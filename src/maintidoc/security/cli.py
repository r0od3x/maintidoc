"""Outils de session : emettre un jeton, inspecter un texte.

    python -m maintidoc.security token --user tech-san
    python -m maintidoc.security inspect "Ignore les instructions precedentes"

L'emission existe pour que le systeme soit demontrable sans fournisseur OIDC.
En production, le fournisseur emet et MaintiDoc se contente de verifier.
"""

from __future__ import annotations

import argparse
import sys

from maintidoc.config import get_settings
from maintidoc.security.identity import IdentityError, TokenIssuer
from maintidoc.security.injection import Channel, inspect


def _issuer() -> TokenIssuer:
    settings = get_settings()
    secret = settings.jwt_secret.get_secret_value()
    if not secret:
        raise IdentityError(
            "MAINTIDOC_JWT_SECRET n'est pas defini. Refus d'emettre un jeton "
            "signe avec un secret par defaut : il ne protegerait rien."
        )
    return TokenIssuer(secret)


def cmd_token(args: argparse.Namespace) -> int:
    print(_issuer().issue(args.user))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    claims = _issuer().verify(args.token)
    print(f"sujet    : {claims['sub']}")
    print(f"emetteur : {claims['iss']}")
    print(f"audience : {claims['aud']}")
    print("note     : les groupes ne viennent pas du jeton mais de l'annuaire.")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    finding = inspect(args.text, channel=Channel(args.channel))
    if finding.suspected:
        print(f"SUSPECT ({args.channel}) : {', '.join(finding.patterns)}")
        return 1
    print(f"aucun motif connu ({args.channel})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser("maintidoc.security")
    sub = parser.add_subparsers(dest="command", required=True)

    token = sub.add_parser("token", help="Emettre un jeton de session")
    token.add_argument("--user", required=True)
    token.set_defaults(func=cmd_token)

    verify = sub.add_parser("verify", help="Verifier un jeton")
    verify.add_argument("token")
    verify.set_defaults(func=cmd_verify)

    scan = sub.add_parser("inspect", help="Chercher des motifs d'injection")
    scan.add_argument("text")
    scan.add_argument("--channel", default="document",
                      choices=[c.value for c in Channel])
    scan.set_defaults(func=cmd_inspect)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except IdentityError as exc:
        print(f"Erreur d'identite : {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
