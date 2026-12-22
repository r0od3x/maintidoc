"""Phase 8 — les murs materiels, et ce que le logiciel peut en faire.

Sur cette machine (4 Go de VRAM, limite de validation a 19,8 Go), BGE-M3 et un
modele de 6 Go ne tiennent pas ensemble : la chaine complete sur le 7B meurt,
alors que le meme 7B appele seul repond. Or la recherche precede toujours la
generation et le graphe est acyclique — aucune arete ne revient sur
`retrieve`. Les encodeurs peuvent donc etre rendus avant de composer.
"""

from __future__ import annotations

import pytest

from maintidoc.retrieval import HashEmbedder, NoReranker, Retriever, VectorStore


class _Releasable(HashEmbedder):
    """Un encodeur qui sait se rendre, comme BGE-M3."""

    def __init__(self, name: str = "liberable") -> None:
        super().__init__(name=name)
        self.releases = 0
        self._model = object()

    def release(self) -> None:
        self.releases += 1
        self._model = None

    @property
    def released(self) -> bool:
        return self._model is None


@pytest.fixture
def store():
    vector_store = VectorStore.memory()
    yield vector_store
    vector_store.close()


def test_releasing_frees_both_encoders(store):
    text, visual = _Releasable("texte"), _Releasable("visuel")
    retriever = Retriever(
        store, text_embedder=text, visual_encoder=visual,
        lexical=None, reranker=NoReranker(),
    )
    freed = retriever.release_encoders()
    assert freed == ["texte", "visuel"]
    assert text.released and visual.released


def test_releasing_tolerates_an_encoder_that_cannot(store):
    """`HashEmbedder` n'a pas de `release()` : ce n'est pas une erreur."""
    retriever = Retriever(
        store, text_embedder=HashEmbedder(name="brut"), visual_encoder=None,
        lexical=None, reranker=NoReranker(),
    )
    assert retriever.release_encoders() == []


def test_a_released_embedder_refuses_to_encode_rather_than_reload():
    """Un rechargement silencieux cacherait vingt secondes de cout.

    Mieux vaut une erreur explicite : celui qui rend le modele doit savoir
    qu'il ne peut plus encoder.
    """
    from maintidoc.retrieval.embeddings import SentenceTransformerEmbedder

    embedder = SentenceTransformerEmbedder.__new__(SentenceTransformerEmbedder)
    embedder.name = "bge-m3-simule"
    embedder._model = None
    with pytest.raises(RuntimeError, match="rendu par release"):
        embedder.encode_query("voyant orange")
    with pytest.raises(RuntimeError, match="rendu par release"):
        embedder.encode_passages(["voyant orange"])


def test_releasing_twice_is_harmless():
    from maintidoc.retrieval.embeddings import SentenceTransformerEmbedder

    embedder = SentenceTransformerEmbedder.__new__(SentenceTransformerEmbedder)
    embedder.name = "bge-m3-simule"
    embedder._model = object()
    embedder.release()
    embedder.release()
    assert embedder.released


# --- le graphe appelle-t-il reellement la liberation ? --------------------


class _SpyRetriever:
    """Compte les liberations, et rend un dossier fixe."""

    def __init__(self) -> None:
        from test_phase7 import FakeRetriever

        self._inner = FakeRetriever()
        self.released = 0

    def retrieve(
        self, question, principal, *, visual_query=None, image=None,
        prefer_documents=None, top_k=8,
    ):
        return self._inner.retrieve(
            question, principal, visual_query=visual_query, image=image,
            prefer_documents=prefer_documents, top_k=top_k,
        )

    def release_encoders(self) -> list[str]:
        self.released += 1
        return ["bge-m3"]


def _run(release: bool) -> _SpyRetriever:
    from maintidoc.agent.budget import BudgetTracker
    from maintidoc.agent.graph import MaintiDocGraph
    from maintidoc.agent.state import initial_state
    from maintidoc.contracts.principal import Principal
    from test_phase7 import _answerer

    retriever = _SpyRetriever()
    graph = MaintiDocGraph(
        retriever,
        _answerer(
            '{"status":"answered","answer":"Avertissement thermique.",'
            '"citations":[{"ref":"SAN-MAN-001:p4:p04_text","quote":"orange"}],'
            '"uncertainties":[]}'
        ),
        release_encoders=release,
    )
    state = initial_state(
        "Que signifie le voyant orange ?",
        Principal(user_id="tech", groups=frozenset({"maintenance"})),
        BudgetTracker(),
    )
    graph.run(state, thread_id=f"release-{release}")
    return retriever


def test_the_graph_releases_before_composing_when_asked():
    assert _run(release=True).released == 1


def test_the_graph_keeps_the_encoders_by_default():
    """Une interface qui sert plusieurs questions paierait un rechargement."""
    assert _run(release=False).released == 0
