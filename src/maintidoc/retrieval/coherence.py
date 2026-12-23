"""Comparaison entre le corpus sur disque et celui que porte l'index.

Defaut 7 : rien n'obligeait l'index vectoriel et le corpus derive a decrire le
meme corpus. La branche lexicale est **reconstruite a chaque demarrage** depuis
`derived/`, tandis que la branche dense interroge un index ecrit une fois pour
toutes — en mode serveur, par une autre machine le cas echeant. Les deux
peuvent donc repondre sur des corpus differents sans que rien ne le signale :
la fusion RRF melange alors des preuves issues de deux etats du monde, et une
citation peut renvoyer a une page qui n'existe plus.

Le cas n'a rien de theorique sur ce poste : l'index serveur de la composition
et l'index fichier sont deux copies distinctes, et seul l'un des deux est
reindexe quand le corpus est regenere.

La comparaison porte sur `document_version` **et sur les listes d'acces**,
toutes deux deja dans chaque charge utile, et non sur un simple decompte : un
corpus regenere a nombre d'elements constant — le cas habituel — laisse le
decompte identique.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass


def signature(document_version: str, acl_groups: Iterable[str]) -> str:
    """Ce qui doit concorder entre le disque et l'index, en une chaine.

    La version seule ne suffit pas, et la premiere redaction de ce module s'en
    contentait. Mesure faite sur ce poste : retirer le groupe parapluie du
    corpus (defaut 14) a change les listes d'acces des 40 documents **sans
    toucher a `document_version`**, reste a `1.0`. Un index non reindexe aurait
    donc continue a servir les anciennes permissions, plus larges, et le
    garde-fou se serait tu — c'est-a-dire precisement le cas le plus grave,
    puisqu'il ne degrade pas le rappel mais le cloisonnement.

    Les groupes sont tries : leur ordre n'a pas de sens, et une permutation ne
    doit pas se lire comme une divergence.
    """
    empreinte = hashlib.sha256(
        "\u001f".join(sorted(acl_groups)).encode("utf-8")
    ).hexdigest()[:12]
    return f"{document_version}|{empreinte}"


@dataclass(frozen=True, slots=True)
class Divergence:
    """Ce qui separe les deux etats, document par document."""

    #: Sur le disque, absents de l'index : invisibles a la branche dense.
    manquants: tuple[str, ...] = ()
    #: Dans l'index, absents du disque : cites sans source consultable.
    orphelins: tuple[str, ...] = ()
    #: Presents des deux cotes, versions differentes.
    perimes: tuple[str, ...] = ()

    @property
    def coherent(self) -> bool:
        return not (self.manquants or self.orphelins or self.perimes)

    def motif(self) -> str:
        """Une ligne lisible, ou une chaine vide si tout concorde."""
        if self.coherent:
            return ""
        parties = []
        if self.perimes:
            parties.append(f"{len(self.perimes)} document(s) a une autre version")
        if self.manquants:
            parties.append(f"{len(self.manquants)} absent(s) de l'index")
        if self.orphelins:
            parties.append(f"{len(self.orphelins)} indexe(s) sans source")
        exemples = ", ".join((self.perimes + self.manquants + self.orphelins)[:3])
        return (
            "l'index et le corpus derive divergent : "
            + " ; ".join(parties)
            + f" (p. ex. {exemples})"
        )


def compare(
    sur_disque: Mapping[str, str], indexes: Mapping[str, str]
) -> Divergence:
    """Compare deux applications `document_id -> document_version`.

    Volontairement sans acces au stockage : la decision est verifiable sans
    index, sans serveur et sans modele.
    """
    cles_disque = set(sur_disque)
    cles_index = set(indexes)
    return Divergence(
        manquants=tuple(sorted(cles_disque - cles_index)),
        orphelins=tuple(sorted(cles_index - cles_disque)),
        perimes=tuple(
            sorted(
                ref
                for ref in cles_disque & cles_index
                if sur_disque[ref] != indexes[ref]
            )
        ),
    )
