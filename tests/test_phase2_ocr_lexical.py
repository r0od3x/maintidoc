"""Phase 2 — le texte lu par l'OCR doit atteindre la branche lexicale.

L'OCR rend l'identifiant d'equipement **sans espace** (`SAN-LAB2000`) la ou le
texte natif du document ecrit `SAN-LAB 2000`. Sans decoupage des blocs
lettres/chiffres, les deux formes ne partagent aucun terme : le texte lu dans
les figures n'apporte alors rien a BM25, la branche qui a precisement ete
ajoutee parce que ce corpus se joue sur des identifiants exacts.
"""

from __future__ import annotations

import pytest

from maintidoc.retrieval.lexical import tokenize


@pytest.mark.parametrize(
    ("ocr_form", "native_form", "attendu"),
    [
        ("SAN-LAB2000", "SAN-LAB 2000", {"lab", "2000"}),
        ("SAN-LAB2200", "SAN-LAB 2200", {"lab", "2200"}),
        ("ONDULEURLAB300", "ONDULEUR-LAB 300", {"300"}),
    ],
)
def test_ocr_and_native_forms_share_terms(ocr_form, native_form, attendu):
    commun = set(tokenize(ocr_form)) & set(tokenize(native_form))
    assert attendu <= commun, (
        f"{ocr_form!r} et {native_form!r} ne partagent que {commun}"
    )


def test_glued_form_remains_searchable_as_is():
    """Le token entier survit : une recherche sur la forme collee reste exacte."""
    assert "lab2000" in tokenize("SAN-LAB2000")


def test_distinct_models_do_not_collide():
    """Le decoupage ne doit pas confondre deux modeles voisins.

    `SAN-LAB 2000` et `SAN-LAB 2200` partagent leur prefixe ; c'est le nombre
    qui les separe, et il doit rester distinct.
    """
    a, b = set(tokenize("SAN-LAB2000")), set(tokenize("SAN-LAB2200"))
    assert "2000" in a and "2000" not in b
    assert "2200" in b and "2200" not in a


def test_plain_words_are_untouched():
    """Un mot sans chiffre ne produit aucun token supplementaire."""
    assert tokenize("voyant orange fixe") == ["voyant", "orange", "fixe"]


def test_accents_are_still_folded():
    """La regle d'origine tient : `degrade` et `degrade` accentue se rejoignent."""
    assert tokenize("dégradé") == tokenize("degrade")
