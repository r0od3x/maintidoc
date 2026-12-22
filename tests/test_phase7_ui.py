"""Phase 7 — interface et deploiement.

Streamlit ne se teste pas sans navigateur, et c'est precisement pourquoi toute
la logique vit dans `maintidoc.ui.pipeline` : ce qui decide quelque chose se
teste ici, en fonctions ordinaires. La vue elle-meme est verifiee a part avec
`streamlit.testing.v1.AppTest`, marquee `models` parce qu'elle charge BGE-M3.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from maintidoc.contracts.common import Element, Modality
from maintidoc.contracts.principal import Principal
from maintidoc.retrieval import (
    Bm25Index,
    HashEmbedder,
    Indexer,
    NoReranker,
    Retriever,
    VectorStore,
)
from maintidoc.ui.pipeline import (
    MODE_COMPLET,
    MODE_RECHERCHE,
    Readiness,
)

# --- l'etat de la chaine, et ses raisons ----------------------------------


def test_the_mode_follows_generation():
    """Sans generation, l'interface annonce le mode recherche."""
    assert Readiness(dense=True, lexical=True).mode == MODE_RECHERCHE
    assert Readiness(dense=True, generation=True).mode == MODE_COMPLET


def test_a_chain_without_any_branch_cannot_search():
    assert not Readiness().can_search
    assert Readiness(lexical=True).can_search
    assert Readiness(visual=True).can_search


def test_every_absence_carries_its_reason():
    """Une soutenance doit pouvoir repondre « pourquoi ? » sans lire un journal."""
    ready = Readiness(
        dense=True, lexical=True,
        reasons={"generation": "modele indisponible", "visual": "desactivee"},
    )
    rows = dict((label, (ok, reason)) for label, ok, reason in ready.as_rows())
    assert rows["Generation"] == (False, "modele indisponible")
    assert rows["Recherche visuelle (CLIP)"] == (False, "desactivee")
    # Ce qui marche n'a pas besoin de justification.
    assert rows["Recherche lexicale (BM25)"][0] is True


# --- la photo du §14.1 ----------------------------------------------------


class _SpyEncoder(HashEmbedder):
    """Compte lequel des deux chemins d'encodage est emprunte."""

    def __init__(self) -> None:
        super().__init__(name="spy-visual")
        self.images = 0
        self.queries = 0

    def encode_images(self, images: list[bytes]) -> np.ndarray:
        self.images += 1
        return super().encode_images(images)

    def encode_query(self, text: str) -> np.ndarray:
        self.queries += 1
        return super().encode_query(text)


_SHA = "d" * 64


def _png() -> bytes:
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (16, 16), (10, 120, 220)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def indexed(tmp_path):
    from maintidoc.ingestion.store import LocalContentStore

    content = LocalContentStore(tmp_path / "objets")
    uri = content.put(_png(), extension="png")
    elements = [
        Element(
            element_id="p01_fig_01", document_id="SAN-2000-MANU",
            document_version="1.0", document_sha256=_SHA, page=1,
            modality=Modality.SCHEMA, text="FIG-01 : panneau avant",
            image_uri=uri, figure_id="FIG-01",
            acl_groups=("maintenance", "maintenance_san"),
            equipment_family="san",
        ),
        Element(
            element_id="p01_text_01", document_id="SAN-2000-MANU",
            document_version="1.0", document_sha256=_SHA, page=1,
            modality=Modality.TEXT,
            text="Le voyant orange fixe signale un avertissement thermique.",
            acl_groups=("maintenance", "maintenance_san"),
            equipment_family="san",
        ),
    ]
    store = VectorStore.memory()
    encoder = _SpyEncoder()
    Indexer(
        store, text_embedder=HashEmbedder(name="hash-text"),
        visual_encoder=encoder, content=content,
    ).build(elements, index_version="test", corpus_version="test")
    encoder.images = 0  # l'indexation en a legitimement encode
    encoder.queries = 0
    yield store, encoder, elements
    store.close()


def test_a_photo_queries_the_visual_space_by_the_image(indexed):
    """§14.1 : la photo interroge l'image, pas une paraphrase textuelle.

    Avant ce correctif la branche visuelle n'acceptait qu'une chaine : une
    photo prise sur site n'avait aucun chemin jusqu'a l'index.
    """
    store, encoder, elements = indexed
    retriever = Retriever(
        store, text_embedder=HashEmbedder(name="hash-text"),
        visual_encoder=encoder, lexical=Bm25Index.build(elements),
        reranker=NoReranker(),
    )
    principal = Principal(
        user_id="tech-san", groups=frozenset({"maintenance", "maintenance_san"})
    )

    retriever.retrieve("voyant orange", principal, image=_png(), top_k=5)
    assert encoder.images == 1, "la photo doit passer par encode_images"
    assert encoder.queries == 0, "aucun encodage textuel quand une photo est fournie"


def test_without_a_photo_the_text_still_drives_the_visual_branch(indexed):
    store, encoder, elements = indexed
    retriever = Retriever(
        store, text_embedder=HashEmbedder(name="hash-text"),
        visual_encoder=encoder, lexical=Bm25Index.build(elements),
        reranker=NoReranker(),
    )
    principal = Principal(
        user_id="tech-san", groups=frozenset({"maintenance", "maintenance_san"})
    )

    retriever.retrieve("voyant orange", principal, top_k=5)
    assert encoder.images == 0
    assert encoder.queries == 1


def test_the_photo_path_still_honours_access_control(indexed):
    """Une photo ne contourne pas le filtre : le §9 avant tout le reste."""
    from maintidoc.retrieval.retriever import AccessDenied

    store, encoder, elements = indexed
    retriever = Retriever(
        store, text_embedder=HashEmbedder(name="hash-text"),
        visual_encoder=encoder, lexical=Bm25Index.build(elements),
        reranker=NoReranker(),
    )
    with pytest.raises(AccessDenied):
        retriever.retrieve(
            "voyant orange",
            Principal(user_id="intrus", groups=frozenset()),
            image=_png(),
        )


# --- la vue elle-meme ------------------------------------------------------


@pytest.mark.models
def test_the_streamlit_script_runs_without_raising():
    """Qu'un serveur reponde 200 ne prouve rien sur le script.

    Streamlit sert la coquille HTML par HTTP et n'execute le script qu'a
    l'ouverture d'une session websocket : un `curl` qui rend 200 laisse donc
    passer une application qui leve a chaque visite. `AppTest` execute
    reellement le script, et c'est ainsi qu'a ete trouve le defaut 15 — le
    verrou exclusif de Qdrant en mode fichier.

    Marque `models` : charge BGE-M3 et ouvre l'index reel, donc hors suite par
    defaut et incompatible avec un autre processus tenant le verrou.
    """
    from streamlit.testing.v1 import AppTest

    from maintidoc.ui.pipeline import StoreBusy

    # Chemin absolu : `from_file` resout le relatif depuis le repertoire
    # courant, qui n'est pas la racine du depot sous pytest.
    script = Path(__file__).resolve().parent.parent / "src/maintidoc/ui/app.py"
    app = AppTest.from_file(str(script), default_timeout=600)
    app.run()

    if app.exception:
        messages = [str(e.value) for e in app.exception]
        if any("already accessed" in m or StoreBusy.__name__ in m for m in messages):
            pytest.skip(f"index deja ouvert par un autre processus : {messages[0]}")
        pytest.fail(f"le script a leve : {messages}")

    assert [m.value for m in app.title], "le titre doit s'afficher"
    labels = {c.label for c in app.checkbox}
    assert "Branche dense (BGE-M3)" in labels
    # Les branches nuisibles sont desactivees par defaut, mesure a l'appui.
    off = {c.label: c.value for c in app.checkbox}
    assert off["Reordonnanceur"] is False, "defaut 9"
    assert off["Branche visuelle (CLIP)"] is False, "defaut 8"
