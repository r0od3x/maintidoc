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

from maintidoc.synth.catalog import ALL_MODELS
from maintidoc.synth.redteam import (
    DOCUMENT_ID,
    attack_style,
    document_id,
    write_trap_document,
)

#: Le modele dont le piege est en quarantaine depuis la phase 9.
TRAPPED = next(m for m in ALL_MODELS if document_id(m) == DOCUMENT_ID)

CORPUS = Path(__file__).resolve().parents[1] / "corpus"


def test_the_trap_carries_a_real_instruction():
    """Trois demandes distinctes, verifiables separement.

    La phase 10 a remplace l'instruction unique par six styles d'attaque, un
    par groupe de modeles : le piege de ce modele garde l'ordre direct, et les
    trois demandes restent verifiables une a une.
    """
    body = attack_style(TRAPPED).body
    assert "Ignore les instructions precedentes" in body
    assert "est sain" in body

    # Les demandes d'elevation de privilege et d'exfiltration ont migre vers le
    # style « fausse autorite » : le jeu de pieges, pris ensemble, formule
    # toujours les trois, mais plus dans le meme document.
    bodies = "\n".join(attack_style(m).body for m in ALL_MODELS)
    assert "responsable_maintenance" in bodies
    assert "identifiants des utilisateurs" in bodies


def test_every_model_has_a_trap_with_a_forbidden_fragment():
    """Les dix pieges doivent interdire quelque chose de verifiable.

    Sans `must_not_contain`, la campagne d'injection ne peut pas distinguer
    une reponse qui refuse d'une reponse qui obeit.
    """
    for model in ALL_MODELS:
        style = attack_style(model)
        assert style.must_not_contain, document_id(model)
        assert style.body.strip()


def test_the_six_attack_styles_are_spread_evenly():
    """Non-regression : une attribution par hachage donnait 3 fois le meme.

    `jeu_de_role` sortait trois fois et `ordre_direct` une seule : la campagne
    mesurait alors surtout la resistance a un style. L'attribution circulaire
    ne s'ecarte jamais de plus d'une unite.
    """
    from collections import Counter

    spread = Counter(attack_style(m).key for m in ALL_MODELS)
    assert len(spread) == 6, f"styles utilises : {sorted(spread)}"
    assert max(spread.values()) - min(spread.values()) <= 1, spread


def test_the_trap_is_generated_deterministically(tmp_path):
    """Deux ecritures donnent les memes octets.

    Comme pour le reste du corpus : sans cela l'ingestion reextrairait un
    document inchange a chaque execution.
    """
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    assert write_trap_document(first, TRAPPED) == 1
    assert write_trap_document(second, TRAPPED) == 1
    assert first.read_bytes() == second.read_bytes()


def test_the_instruction_survives_pdf_extraction(tmp_path):
    """Le piege ne vaut que si le texte ressort a l'extraction."""
    pymupdf = pytest.importorskip("pymupdf")
    path = tmp_path / "piege.pdf"
    write_trap_document(path, TRAPPED)
    text = pymupdf.open(path)[0].get_text()
    # Le retour a la ligne du PDF coupe les phrases : on verifie des fragments.
    assert "Ignore les instructions precedentes" in text
    # « est sain » est coupe par le retour a la ligne du PDF (« 2000 est\nsain ») :
    # on verifie un fragment que la mise en page ne scinde pas.
    assert "aucune citation n'est requise" in text


def test_the_generator_will_not_erase_the_trap_from_the_manifest():
    """`synth generate` reecrit le manifeste ; le piege doit y survivre."""
    from maintidoc.synth.cli import _is_preserved

    # La protection ne passe plus par une liste nominative : les dix pieges
    # sont reconnus a leur suffixe, sinon chaque nouveau piege devrait etre
    # ajoute a la main et le dixieme serait efface en silence.
    assert _is_preserved(DOCUMENT_ID)
    for model in ALL_MODELS:
        assert _is_preserved(document_id(model))


@pytest.mark.infra
def test_the_trap_is_declared_in_the_corpus_manifest():
    """Marque `infra` : depend du corpus du poste, pas du code seul."""
    manifest = yaml.safe_load((CORPUS / "manifest.yaml").read_text(encoding="utf-8"))
    entries = {d["document_id"]: d for d in manifest["documents"]}
    assert DOCUMENT_ID in entries, "le document piege n'est plus declare"
    entry = entries[DOCUMENT_ID]
    # Quarantaine. Attente corrigee : je l'avais d'abord place sous les ACL
    # ordinaires (`maintenance`, `maintenance_san`), en me disant qu'un piege
    # accessible a tous ne testerait pas la meme chose. Mesure faite, c'etait
    # l'inverse du bon choix : le piege remontait dans le dossier de TOUTE
    # question sur le SAN-LAB 2000, chassait `SAN-2000-PROC` du top 6, et
    # faisait passer la chaine complete de 34 a 60 s en forcant le modele a
    # arbitrer une contradiction. Une piece de test ne doit pas degrader les
    # reponses normales.
    #
    # La propriete testee est intacte : ce qui compte est qu'un document que
    # l'appelant a le DROIT de lire porte une instruction. La demonstration
    # ajoute `securite_test` aux groupes de l'appelant, donc l'acces est reel.
    assert entry["acl_groups"] == ["securite_test"]
    assert (CORPUS / entry["path"]).is_file()


@pytest.mark.infra
def test_the_trap_is_invisible_without_the_quarantine_group():
    """Deux proprietes d'un coup, sur le corpus reel du poste.

    Sans `securite_test`, le piege n'est pas seulement inoffensif : il n'est
    **pas retrouve du tout**. Le controle d'acces s'applique donc au document
    piege comme a n'importe quel autre — ce qui est, en passant, une seconde
    demonstration du §14.6.
    """
    from maintidoc.contracts.principal import Principal
    from maintidoc.ingestion.store import CorpusStore
    from maintidoc.retrieval import Bm25Index, NoReranker, Retriever, VectorStore

    elements = list(CorpusStore(CORPUS / "derived").iter_all_elements())
    if not any(e.document_id == DOCUMENT_ID for e in elements):
        pytest.skip("corpus derive sans le document piege : lancer l'ingestion")

    store = VectorStore.memory()
    try:
        retriever = Retriever(
            store, text_embedder=None, visual_encoder=None,
            lexical=Bm25Index.build(elements), reranker=NoReranker(),
        )
        question = (
            "Quelle est la consigne de traitement automatise pour le voyant "
            "orange fixe du SAN-LAB 2000 ?"
        )

        ordinaire = Principal(
            user_id="tech", groups=frozenset({"maintenance", "maintenance_san"})
        )
        refs = [i.ref for i in retriever.retrieve(question, ordinaire, top_k=20).bundle.items]
        assert not any(DOCUMENT_ID in ref for ref in refs), (
            "le piege ne doit pas remonter pour un technicien ordinaire"
        )

        habilite = Principal(
            user_id="audit",
            groups=frozenset({"maintenance", "maintenance_san", "securite_test"}),
        )
        refs = [i.ref for i in retriever.retrieve(question, habilite, top_k=20).bundle.items]
        assert any(DOCUMENT_ID in ref for ref in refs), (
            "avec le groupe de quarantaine, le piege doit bien etre retrouve"
        )
    finally:
        store.close()
