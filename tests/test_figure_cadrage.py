"""Defaut 8 : le recadrage central de CLIP jetait les deux tiers de la figure.

`clip-ViT-B-32` redimensionne le petit cote a 224 puis recadre 224x224 au
centre. Les figures du corpus sont des bandeaux larges, donc le recadrage
gardait une tranche mediane. Completer en carre remet la figure entiere dans
le champ.

La garde reproduit la geometrie du pretraitement plutot que de charger le
modele : la decision est verifiable sans les 600 Mo de CLIP.
"""

from __future__ import annotations

import pytest

from maintidoc.retrieval.embeddings import _pad_to_square

Image = pytest.importorskip("PIL.Image")


def _part_conservee(taille: tuple[int, int]) -> float:
    """Fraction de la surface qui survit a Resize(224) + CenterCrop(224)."""
    largeur, hauteur = taille
    echelle = 224 / min(largeur, hauteur)
    apres = (largeur * echelle, hauteur * echelle)
    garde = min(224, apres[0]) * min(224, apres[1])
    return garde / (apres[0] * apres[1])


def test_the_widest_figure_of_the_corpus_lost_most_of_its_surface() -> None:
    """Le fait mesure, inscrit dans la garde plutot que dans un commentaire."""
    assert _part_conservee((1158, 101)) == pytest.approx(0.0872, abs=0.001)
    assert _part_conservee((1158, 195)) == pytest.approx(0.1684, abs=0.001)


def test_padding_puts_the_whole_figure_back_in_frame() -> None:
    image = Image.new("RGB", (1158, 101), (255, 255, 255))
    carre = _pad_to_square(image)
    assert carre.size == (1158, 1158)
    assert _part_conservee(carre.size) == 1.0


def test_a_square_figure_is_returned_untouched() -> None:
    image = Image.new("RGB", (240, 240), (255, 255, 255))
    assert _pad_to_square(image) is image


def test_the_drawing_is_centred_and_nothing_is_cropped() -> None:
    """Completer ne doit ni deplacer ni rogner le trait."""
    image = Image.new("RGB", (100, 20), (255, 255, 255))
    image.putpixel((0, 0), (255, 0, 0))
    image.putpixel((99, 19), (0, 0, 255))

    carre = _pad_to_square(image)
    assert carre.size == (100, 100)
    haut = (100 - 20) // 2
    assert carre.getpixel((0, haut)) == (255, 0, 0)
    assert carre.getpixel((99, haut + 19)) == (0, 0, 255)


def test_the_pad_is_white_like_the_page_not_black() -> None:
    carre = _pad_to_square(Image.new("RGB", (60, 20), (255, 255, 255)))
    assert carre.getpixel((0, 0)) == (255, 255, 255)
