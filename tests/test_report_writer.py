"""Un rapport mesure ne doit pas pouvoir etre detruit par son propre affichage.

`_write` imprimait la charge **avant** de l'ecrire. Sur une console Windows en
cp1252, `print` leve `UnicodeEncodeError` des qu'elle contient un accent. Le
jour ou le rapport de citations s'est mis a transporter les justifications du
verificateur — redigees en francais par le modele — la campagne a tourne
trente-cinq minutes, mesure ses dix scenarios, puis tout perdu sur la ligne
d'affichage. Le fichier n'a jamais ete ecrit.

Deux proprietes a tenir, et la premiere est un ordre d'operations :
l'artefact avant l'echo, et un echo qui ne peut pas faire echouer la campagne.
"""

from __future__ import annotations

import io
import json
import sys

ACCENTED = {
    "soutien_des_citations": 0.7586,
    "refutations_detail": [
        {
            "reference": "SAN-2200-NOTE:p1:p01_text_01",
            "verdict": "unsupported",
            # Ce qui a casse la campagne : la justification du modele
            # contenait sept caracteres que cp1252 ne sait pas encoder.
            # Lesquels, exactement, on ne le saura pas — le rapport a ete
            # detruit par l'affichage meme qui a echoue, ce qui est tout le
            # sujet de ce test. `é` ne suffit pas a le reproduire : cp1252
            # l'encode tres bien. Il faut un caractere hors de sa table, et
            # un modele entraine sur du chinois en produit (fleche, CJK).
            "justification": "le passage décrit un équipement différent → 中",
        }
    ],
}


class _Cp1252Stdout:
    """Une console Windows qui ne sait pas encoder un accent.

    Ecrite a la main plutot qu'avec `io.TextIOWrapper` : celui-ci **tamponne**,
    si bien que `UnicodeEncodeError` ne survient qu'au vidage. Un faux qui
    tamponne laissait passer le defaut — le premier jet de ce test passait
    aussi bien avec le bug que sans lui. Ici l'encodage a lieu dans `write`,
    comme sur une vraie console non tamponnee.
    """

    encoding = "cp1252"

    def __init__(self) -> None:
        self.buffer = io.BytesIO()

    def write(self, text: str) -> int:
        self.buffer.write(text.encode("cp1252", errors="strict"))
        return len(text)

    def flush(self) -> None:
        pass


def test_the_report_is_written_before_it_is_printed(tmp_path, monkeypatch) -> None:
    """Le fichier existe et est complet, meme si l'affichage echoue."""
    from maintidoc.evaluation.cli import _write

    out = tmp_path / "rapport.json"
    console = _Cp1252Stdout()
    monkeypatch.setattr(sys, "stdout", console)

    _write(ACCENTED, out)

    assert out.is_file(), "le rapport n'a pas ete ecrit"
    written = json.loads(out.read_text(encoding="utf-8"))
    # Rien n'est perdu ni substitue dans le fichier : il est en UTF-8.
    assert written["refutations_detail"][0]["justification"] == (
        "le passage décrit un équipement différent → 中"
    )
    assert written["soutien_des_citations"] == 0.7586


def test_an_unencodable_console_does_not_raise(tmp_path, monkeypatch) -> None:
    """La campagne survit a sa console. C'est tout ce qu'on lui demande."""
    from maintidoc.evaluation.cli import _write

    console = _Cp1252Stdout()
    monkeypatch.setattr(sys, "stdout", console)

    # Sans fichier de sortie : il ne reste que l'echo, et il doit tenir.
    _write(ACCENTED, None)

    console.flush()
    echoed = console.buffer.getvalue()
    assert echoed, "rien n'a ete affiche"
    # Les accents sont remplaces, pas perdus en silence ni fatals.
    assert b"soutien_des_citations" in echoed
