"""Journal d'audit : qui a demande quoi, et ce qui lui a ete refuse.

Le §9 exige une journalisation. Le depot n'en avait **aucune** dans `src/` : le
serveur MCP ecrivait bien une table `audit`, mais rien d'autre dans la chaine
ne laissait de trace — ni une question posee, ni un dossier de preuves
constitue, ni un acces refuse par le filtre ACL.

## Ce qui n'est pas journalise, et pourquoi

Le §9 demande des metadonnees, pas des pieces. Ne sont donc jamais ecrits :

  * le **contenu** des documents ou des extraits — le journal deviendrait une
    copie du corpus, echappant au filtre ACL qui protege l'original ;
  * la **valeur** d'un jeton d'approbation — un journal lisible par
    l'exploitation rendrait rejouable ce qui est a usage unique ;
  * le **texte** des questions, qui peut citer un document.

Sont ecrits : qui, quand, quel outil, sur quel equipement, autorise ou non, et
pourquoi. De quoi reconstituer une sequence sans rien reveler de ce qu'elle a
porte.

Le journal note les **refus** autant que les succes. Un journal qui ne garde
que ce qui a reussi n'est pas une piste d'audit mais un compteur de reussites :
une tentative d'acces repoussee est precisement ce qu'une enquete cherche.
"""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

LOGGER_NAME = "maintidoc.audit"


class AuditEvent(StrEnum):
    QUESTION_RECEIVED = "question_received"
    ACCESS_DENIED = "access_denied"
    # Une identite declaree par l'appelant n'est ni un acces refuse ni un acces
    # normal : elle merite son propre evenement, pour qu'une recherche dans le
    # journal puisse la compter.
    IDENTITY_SELF_ASSERTED = "identity_self_asserted"
    IDENTITY_VERIFIED = "identity_verified"
    EVIDENCE_SELECTED = "evidence_selected"
    MODEL_CALLED = "model_called"
    ANSWER_PRODUCED = "answer_produced"
    BUDGET_EXCEEDED = "budget_exceeded"
    APPROVAL_ISSUED = "approval_issued"
    APPROVAL_REFUSED = "approval_refused"
    TICKET_CREATED = "ticket_created"
    INJECTION_SUSPECTED = "injection_suspected"


# Toute cle dont le nom evoque un contenu ou un secret est refusee a l'ecriture.
# Une liste de mots n'est pas une preuve, mais elle attrape l'erreur ordinaire :
# ajouter `excerpt=` a un appel existant, sans y penser.
FORBIDDEN_KEYS = frozenset({
    "text", "excerpt", "content", "passage", "answer_text", "question_text",
    "token", "approval_token", "secret", "password", "description", "prompt",
})


class RedactionError(Exception):
    """On a tente d'ecrire dans le journal ce qui n'y a pas sa place."""


@dataclass
class AuditLog:
    """Ecrit une ligne JSON par evenement, sur le journal standard.

    JSON parce qu'une piste d'audit se relit par machine : un format libre
    oblige a reecrire un analyseur a chaque question posee au journal.
    """

    logger: logging.Logger = field(
        default_factory=lambda: logging.getLogger(LOGGER_NAME)
    )

    def write(
        self,
        event: AuditEvent,
        *,
        user_id: str,
        allowed: bool = True,
        equipment_id: str | None = None,
        reason: str = "",
        **details: Any,
    ) -> dict[str, Any]:
        forbidden = FORBIDDEN_KEYS.intersection(details)
        if forbidden:
            raise RedactionError(
                f"Champs interdits dans le journal : {sorted(forbidden)}. "
                "Le journal porte des metadonnees, pas des pieces."
            )
        line = {
            "at": datetime.now(UTC).isoformat(),
            "event": str(event),
            "user_id": user_id,
            "equipment_id": equipment_id,
            "allowed": allowed,
            "reason": reason,
            **details,
        }
        self.logger.info(json.dumps(line, ensure_ascii=False, sort_keys=True))
        return line

    # --- raccourcis nommes, pour que les appels se ressemblent -------------

    def access_denied(self, *, user_id: str, reason: str, **details: Any) -> None:
        self.write(
            AuditEvent.ACCESS_DENIED,
            user_id=user_id, allowed=False, reason=reason, **details,
        )

    def evidence_selected(
        self, *, user_id: str, refs: Iterable[str], branches: dict[str, int]
    ) -> None:
        """Les references, pas les extraits.

        Une reference est verifiable par quelqu'un qui a deja le droit de lire
        le document ; un extrait l'est par quiconque lit le journal.
        """
        refs = list(refs)
        self.write(
            AuditEvent.EVIDENCE_SELECTED,
            user_id=user_id,
            refs=refs,
            evidence_count=len(refs),
            branches=branches,
        )

    def injection_suspected(
        self, *, user_id: str, channel: str, ref: str | None, patterns: list[str]
    ) -> None:
        self.write(
            AuditEvent.INJECTION_SUSPECTED,
            user_id=user_id, allowed=False,
            reason=f"Motifs d'injection sur le canal {channel}",
            channel=channel, ref=ref, patterns=patterns,
        )


def configure(stream=None, *, level: int = logging.INFO) -> logging.Logger:
    """Branche le journal d'audit sur un flux, une seule fois.

    Par defaut la **sortie d'erreur** : la sortie standard appartient au
    protocole MCP, et une ligne d'audit egaree y rendrait la session illisible
    pour le client. Le defaut doit etre celui qui ne casse rien.
    """
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False
    for existing in list(logger.handlers):
        logger.removeHandler(existing)
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    return logger
