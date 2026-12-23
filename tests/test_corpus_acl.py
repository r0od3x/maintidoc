"""Invariants des listes d'acces du corpus.

Le defaut 14 est connu : `maintenance` est un groupe parapluie que la plupart
des documents accordent, et tout technicien le porte. L'etancheite 1,000 est
mesuree sur des appelants qui ne le portent pas ; en mode jeton, ou les
groupes viennent de l'annuaire, la meme question fait remonter des documents
d'une autre famille.

La demonstration du §14.6 en mode jeton repose donc sur les seuls documents
qui **n'accordent pas** le parapluie. Si une regeneration du corpus leur
ajoutait `maintenance`, le deroule cesserait de montrer quoi que ce soit, en
silence : le filtre continuerait de fonctionner, et les sources interdites
remonteraient quand meme.

Ces tests figent l'invariant dont depend le deroule, et comptent l'etendue du
parapluie pour que le chiffre cite dans la fiche de limites reste verifiable.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

MANIFEST = Path(__file__).resolve().parents[1] / "corpus" / "manifest.yaml"
UMBRELLA = "maintenance"
#: Les equipements reserves, cites par le deroule de demonstration.
RESTRICTED_PREFIXES = ("SAN-R240-", "UPS-R1500-")


def _documents() -> list[dict]:
    if not MANIFEST.is_file():
        pytest.skip("Manifeste absent du depot")
    loaded = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    if isinstance(loaded, dict) and "documents" in loaded:
        return loaded["documents"]
    return loaded


@pytest.fixture(scope="module")
def documents() -> list[dict]:
    return _documents()


def test_the_restricted_equipment_never_grants_the_umbrella(documents):
    """C'est l'invariant dont depend la demonstration en mode jeton."""
    offenders = [
        doc["document_id"]
        for doc in documents
        if doc["document_id"].startswith(RESTRICTED_PREFIXES)
        and UMBRELLA in doc.get("acl_groups", [])
    ]
    assert not offenders, (
        f"{offenders} accordent `{UMBRELLA}`, que tout technicien porte : "
        "la demonstration du §14.6 en mode jeton ne montre plus rien. "
        "Choisir un autre equipement ou retirer le parapluie."
    )


def test_the_restricted_equipment_still_exists(documents):
    """Sans ces documents, le test precedent passe en ne verifiant rien."""
    found = {
        prefix: sum(
            1 for doc in documents if doc["document_id"].startswith(prefix)
        )
        for prefix in RESTRICTED_PREFIXES
    }
    missing = sorted(p for p, n in found.items() if n == 0)
    assert not missing, (
        f"Aucun document {missing} : le deroule du §14.6 cite un equipement "
        "qui n'est plus dans le corpus."
    )


def test_no_document_grants_the_umbrella_any_more(documents):
    """Le defaut 14 est corrige : la propriete est inversee, pas supprimee.

    Ce test demandait l'inverse, et il avait raison de le demander : tant que
    le parapluie existait, la fiche de limites devait le declarer ouvert. Son
    message d'echec disait precisement quoi faire le jour ou il disparaitrait.
    C'est ce jour-la.

    Mesure a l'appui : « Que signifie le voyant orange fixe sur le SAN-LAB
    2000 ? », identite `tech-nrj` lue dans l'annuaire — **5 documents SAN
    visibles avant, 0 apres**.
    """
    coupables = sorted(
        doc["document_id"]
        for doc in documents
        if UMBRELLA in doc.get("acl_groups", [])
    )
    assert coupables == [], (
        f"{coupables} accordent encore `{UMBRELLA}`, que tout technicien "
        "porte : le cloisonnement en mode jeton ne vaudrait plus rien."
    )


def test_every_document_is_still_readable_by_somebody(documents):
    """Retirer un groupe ne doit pas rendre un document inaccessible a tous.

    Sans cette garde, la correction du defaut 14 pourrait « etancher » le
    corpus en le rendant illisible, ce qui passerait pour un succes dans
    toutes les mesures de fuite.
    """
    orphelins = [
        doc["document_id"] for doc in documents if not doc.get("acl_groups")
    ]
    assert orphelins == [], f"{orphelins} n'accordent aucun groupe"
