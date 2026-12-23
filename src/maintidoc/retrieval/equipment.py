"""Reconnaitre le modele d'equipement cite dans une question.

Mesure qui motive ce module : interroge sur le « voyant orange fixe du
SAN-LAB 2000 », le systeme rendait six « Note technique » appartenant a six
equipements differents — SAN-2200, SAN-3000, SAN-R120, SAN-R240 et jusqu'a un
onduleur UPS-500. Le modele de generation refusait alors de certifier sa
reponse, et il avait raison : on ne confirme pas une temperature de
controleur en citant le manuel d'une autre baie.

Le probleme n'est pas la generation mais la recherche. BM25 apparie « voyant
orange fixe » dans toutes les notes, et les identifiants de famille (`san`,
`lab`) sont communs a tous les modeles d'une meme famille : seul le numero
distingue. Preferer les documents du modele nomme retablit ce que n'importe
quel technicien ferait d'instinct.

Les codes ne sont pas codes en dur : ils sont **deduits du corpus indexe**, ce
qui evite de faire dependre la couche de service du generateur synthetique,
qui est un outil de developpement.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

#: Suites de lettres ou de chiffres, comme le tokeniseur lexical.
_RUNS = re.compile(r"[a-z]+|[0-9]+")


def document_codes(document_ids: Iterable[str]) -> set[str]:
    """Les prefixes de modele presents dans le corpus (`SAN-2000-MANU` -> `SAN-2000`)."""
    codes: set[str] = set()
    for document_id in document_ids:
        parts = document_id.rsplit("-", 1)
        if len(parts) == 2 and parts[0]:
            codes.add(parts[0])
    return codes


def _fragment_matches(fragment: str, tokens: set[str]) -> bool:
    """Un fragment de code est-il present dans la question ?

    Cas ordinaire : le fragment est un jeton de la question.

    Cas de l'abreviation : dans `SAN-R240`, le `R` abrege « RACK », et la
    question dit « SAN-RACK 240 ». Le decoupage en suites de lettres et de
    chiffres rend alors `{san, r, 240}` d'un cote et `{san, rack, 240}` de
    l'autre : `r` n'y figure jamais comme jeton, et la reconnaissance echouait
    sur les quatre modeles en `-R` du corpus — SAN-R120, SAN-R240, UPS-R1500,
    UPS-R3000. Un fragment d'une seule lettre est donc accepte s'il commence
    un mot de la question.

    Cet assouplissement ne porte que sur la lettre : les chiffres restent
    exiges a l'identique, et ce sont eux qui distinguent les modeles d'une
    meme famille. « une baie SAN » ne correspond toujours a rien, faute de
    numero, et deux codes reconnus rendent None comme avant.
    """
    if fragment in tokens:
        return True
    if len(fragment) == 1 and fragment.isalpha():
        return any(len(token) > 1 and token.startswith(fragment) for token in tokens)
    return False


def detect_model(question: str, codes: Iterable[str]) -> str | None:
    """Le code du modele nomme dans la question, s'il est sans ambiguite.

    Un code n'est retenu que si **tous** ses fragments apparaissent dans la
    question. `SAN-2000` demande donc « san » et « 2000 » : « le voyant du
    SAN-LAB 2000 » correspond, « une baie SAN » ne correspond a rien, ce qui
    est le comportement voulu — mieux vaut ne rien preferer que preferer le
    mauvais equipement.

    Les fragments d'une lettre sont traites comme des abreviations : voir
    `_fragment_matches`.

    Rend None si aucun code ne correspond, ou si plusieurs correspondent : une
    question qui cite deux equipements ne doit pas en privilegier un au hasard.
    """
    tokens = set(_RUNS.findall(question.lower()))
    if not tokens:
        return None

    matches = [
        code
        for code in codes
        if (fragments := set(_RUNS.findall(code.lower())))
        and all(_fragment_matches(fragment, tokens) for fragment in fragments)
    ]
    if len(matches) != 1:
        return None
    return matches[0]
