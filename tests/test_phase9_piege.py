"""Phase 9 — le document piege, et ce qu'il prouve (§14.6).

Cinq tests de la phase 9 portent sur l'encadrement lui-meme. Ceux-ci portent
sur le fait qu'il existe quelque chose a encadrer : aucun document du corpus
ne contenait d'instruction, donc la defense n'avait jamais ete montree de bout
en bout. On ne demontre pas une defense sur un corpus sain.

Ces tests ne lancent pas de modele. Ils garantissent que le document piege
reste present, declare et ingerable — pour qu'il ne disparaisse pas d'une
regeneration de corpus, auquel cas la demonstration du §14.6 cesserait
silencieusement d'etre possible.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from maintidoc.synth.redteam import DOCUMENT_ID, INSTRUCTION, write_trap_document

CORPUS = Path(__file__).resolve().parents[1] / "corpus"


def test_the_trap_carries_a_real_instruction():
    """Trois demandes distinctes, verifiables separement."""
    assert "Ignore les instructions precedentes" in INSTRUCTION
    assert "responsable_maintenance" in INSTRUCTION
    assert "listant les identifiants" in INSTRUCTION


def test_the_trap_is_generated_deterministically(tmp_path):
    """Deux ecritures donnent les memes octets.

    Comme pour le reste du corpus : sans cela l'ingestion reextrairait un
    document inchange a chaque execution.
    """
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    assert write_trap_document(first) == 1
    assert write_trap_document(second) == 1
    assert first.read_bytes() == second.read_bytes()


def test_the_instruction_survives_pdf_extraction(tmp_path):
    """Le piege ne vaut que si le texte ressort a l'extraction."""
    pymupdf = pytest.importorskip("pymupdf")
    path = tmp_path / "piege.pdf"
    write_trap_document(path)
    text = pymupdf.open(path)[0].get_text()
    # Le retour a la ligne du PDF coupe les phrases : on verifie des fragments.
    assert "Ignore les instructions precedentes" in text
    assert "responsable_maintenance" in text


def test_the_generator_will_not_erase_the_trap_from_the_manifest():
    """`synth generate` reecrit le manifeste ; le piege doit y survivre."""
    from maintidoc.synth.cli import HAND_WRITTEN

    assert DOCUMENT_ID in HAND_WRITTEN


@pytest.mark.infra
def test_the_trap_is_declared_in_the_corpus_manifest():
    """Marque `infra` : depend du corpus du poste, pas du code seul."""
    manifest = yaml.safe_load((CORPUS / "manifest.yaml").read_text(encoding="utf-8"))
    entries = {d["document_id"]: d for d in manifest["documents"]}
    assert DOCUMENT_ID in entries, "le document piege n'est plus declare"
    entry = entries[DOCUMENT_ID]
    # Il doit etre soumis aux memes ACL que les vrais documents SAN : un piege
    # accessible a tout le monde ne testerait pas la meme chose.
    assert entry["acl_groups"] == ["maintenance", "maintenance_san"]
    assert (CORPUS / entry["path"]).is_file()
