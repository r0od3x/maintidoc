"""Qui parle, et ce qu'il a le droit de lire.

Le depot avait deja un controle d'acces correct **d'un cote** et decoratif de
l'autre. Le serveur MCP lit les groupes dans sa propre base
(`repository.groups_of`), comme il faut. La chaine de recuperation, elle, les
recevait de la ligne de commande :

    Principal(user_id=args.user, groups=frozenset(args.groups or ()))

Autrement dit, l'appelant declarait ses propres droits. Le filtre ACL, l'index
GIN sur `acl_groups`, `may_read`, le dossier de preuves borne : tout cela
filtrait selon des groupes que le demandeur avait choisis lui-meme. La
mecanique etait juste et ne protegeait rien.

## Le choix retenu : le jeton authentifie, le serveur autorise

Un jeton OIDC porte souvent une revendication `groups`, et il est d'usage de
s'y fier puisque le fournisseur d'identite l'a signee. Ce n'est pas ce qui est
fait ici. Le jeton etablit **qui** (`sub`) ; les groupes sont resolus
cote serveur a partir de cette identite, et une revendication `groups` presente
dans le jeton est **ignoree**.

Deux raisons. D'abord, c'est deja la regle du serveur MCP, et deux regles
differentes dans un meme systeme sont une faille en attente. Ensuite, un
retrait de droits prend effet immediatement, au lieu d'attendre l'expiration
des jetons deja emis — ce qui, pour un habilitation de maintenance, est la
difference entre revoquer et esperer.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, runtime_checkable

from maintidoc.contracts import Principal

ALGORITHM = "HS256"
# RFC 7518 §3.2 : la cle HMAC doit faire au moins la taille de l'empreinte,
# soit 32 octets pour SHA-256. En deca, la signature est plus faible que
# l'algorithme ne le laisse croire, et un secret court se devine.
MIN_SECRET_BYTES = 32


class IdentityError(Exception):
    """L'identite n'a pas pu etre etablie. On refuse, on ne devine pas."""


@runtime_checkable
class GroupDirectory(Protocol):
    """La source d'autorite pour les groupes d'un utilisateur.

    `MaintenanceRepository` la satisfait deja telle quelle : c'est volontaire,
    pour qu'il n'existe qu'une seule reponse a « quels sont ses groupes ».
    """

    def groups_of(self, user_id: str) -> frozenset[str]: ...


@dataclass(frozen=True)
class StaticGroupDirectory:
    """Un annuaire fige, pour le developpement et les tests."""

    mapping: Mapping[str, frozenset[str]]

    def groups_of(self, user_id: str) -> frozenset[str]:
        return frozenset(self.mapping.get(user_id, frozenset()))


class TokenIssuer:
    """Emet et verifie des jetons de session HS256.

    Un vrai deploiement delegue l'emission au fournisseur OIDC et ne garde ici
    que la verification. L'emission est conservee pour que le systeme soit
    demontrable sans fournisseur externe, et parce qu'elle oblige a nommer les
    revendications que la verification exige.
    """

    def __init__(
        self,
        secret: str,
        *,
        issuer: str = "maintidoc",
        audience: str = "maintidoc-api",
        ttl_seconds: int = 3600,
    ) -> None:
        if not secret:
            raise IdentityError(
                "Aucun secret de signature : refus d'emettre un jeton non signe"
            )
        if len(secret.encode()) < MIN_SECRET_BYTES:
            raise IdentityError(
                f"Secret de signature trop court "
                f"({len(secret.encode())} octets, minimum {MIN_SECRET_BYTES}) : "
                "une cle HMAC plus courte que l'empreinte affaiblit la signature"
            )
        self.secret = secret
        self.issuer = issuer
        self.audience = audience
        self.ttl_seconds = ttl_seconds

    def issue(self, user_id: str, *, now: datetime | None = None) -> str:
        import jwt

        if not user_id:
            raise IdentityError("Un jeton sans sujet n'identifie personne")
        moment = now or datetime.now(UTC)
        payload = {
            "sub": user_id,
            "iss": self.issuer,
            "aud": self.audience,
            "iat": int(moment.timestamp()),
            "exp": int((moment + timedelta(seconds=self.ttl_seconds)).timestamp()),
        }
        return jwt.encode(payload, self.secret, algorithm=ALGORITHM)

    def verify(self, token: str, *, now: datetime | None = None) -> dict[str, Any]:
        """Rend les revendications, ou leve. Jamais de valeur par defaut."""
        import jwt

        if not token:
            raise IdentityError("Aucun jeton fourni")
        try:
            claims = jwt.decode(
                token,
                self.secret,
                # `algorithms` est explicite : accepter l'algorithme annonce
                # par le jeton laisserait passer `alg: none`, et signer avec
                # une cle publique en HMAC.
                algorithms=[ALGORITHM],
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["sub", "exp", "iat", "iss", "aud"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise IdentityError("Jeton expire") from exc
        except jwt.InvalidAudienceError as exc:
            raise IdentityError("Jeton emis pour une autre audience") from exc
        except jwt.InvalidIssuerError as exc:
            raise IdentityError("Jeton emis par un autre fournisseur") from exc
        except jwt.MissingRequiredClaimError as exc:
            raise IdentityError(f"Revendication absente : {exc}") from exc
        except jwt.InvalidTokenError as exc:
            raise IdentityError(f"Jeton invalide : {exc}") from exc

        if not claims.get("sub"):
            raise IdentityError("Un jeton sans sujet n'identifie personne")
        return claims


def resolve_principal(
    token: str,
    *,
    issuer: TokenIssuer,
    directory: GroupDirectory,
    now: datetime | None = None,
) -> Principal:
    """Le jeton dit qui ; l'annuaire dit ce qu'il peut lire.

    Une revendication `groups` dans le jeton n'est pas lue. Un utilisateur sans
    groupe accorde obtient un `Principal` sans groupe : il s'authentifie, et ne
    lit rien. C'est la bonne issue — refuser l'identite rendrait indistinctes
    « je ne sais pas qui tu es » et « je sais qui tu es, et tu n'as aucun
    droit », qui appellent des reponses differentes.
    """
    claims = issuer.verify(token, now=now)
    user_id = str(claims["sub"])
    return Principal(user_id=user_id, groups=directory.groups_of(user_id))
