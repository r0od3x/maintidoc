"""Phase 2 — changer de modele d'embedding sans detruire l'index.

Le garde-fou de dimension fonctionnait : il refusait d'ecrire des vecteurs de
1024 dans une collection de 64. Mais il renvoyait vers `--recreate`, et
`--recreate` corrompait l'index — en mode local, `delete_collection()` retire
la collection de `meta.json` sans supprimer son `storage.sqlite`. La
collection renaissait donc avec des metadonnees a 1024 et un stockage encore
peuple de vecteurs a 64 ; le chargement suivant construisait un tableau a
partir des deux et echouait, rendant l'index **impossible a ouvrir**.

Le message d'erreur envoyait vers la seule commande qui detruisait l'index
qu'il protegeait.
"""

from __future__ import annotations

import numpy as np
import pytest

from maintidoc.retrieval.store import Space, VectorStore


def _write(path, dimension: int, *, count: int = 3, purge=()) -> None:
    store = VectorStore.local(path, purge=purge)
    try:
        store.ensure_collection(Space.TEXT, dimension, recreate=bool(purge))
        store.upsert(
            Space.TEXT,
            np.full((count, dimension), 0.1, dtype=np.float32),
            [{"ref": f"r{i}"} for i in range(count)],
        )
    finally:
        store.close()


def test_a_dimension_change_is_refused_without_recreate(tmp_path):
    """Le garde-fou d'origine : ne pas melanger les dimensions en silence."""
    path = tmp_path / "qdrant"
    _write(path, 64)

    store = VectorStore.local(path)
    try:
        with pytest.raises(ValueError, match="64 dimensions"):
            store.ensure_collection(Space.TEXT, 1024)
    finally:
        store.close()


def test_recreate_purges_the_storage_so_the_dimension_can_change(tmp_path):
    """Le defaut lui-meme : apres `--recreate`, l'index doit rester lisible."""
    path = tmp_path / "qdrant"
    _write(path, 64)
    _write(path, 1024, purge=[Space.TEXT])

    store = VectorStore.local(path)
    try:
        assert store.client.get_collection(Space.TEXT.collection).config.params.vectors.size == 1024
        assert store.count(Space.TEXT) == 3
    finally:
        store.close()


def test_the_index_reopens_after_a_dimension_change(tmp_path):
    """L'index corrompu ne s'ouvrait plus du tout : c'est le symptome a nier."""
    path = tmp_path / "qdrant"
    _write(path, 64)
    _write(path, 1024, purge=[Space.TEXT])

    store = VectorStore.local(path)  # Leve `inhomogeneous shape` sans le correctif.
    store.close()


def test_purge_only_removes_the_collections_it_is_given(tmp_path):
    """`--recreate --no-visual` ne doit pas jeter un index visuel non remplace."""
    path = tmp_path / "qdrant"
    store = VectorStore.local(path)
    try:
        store.ensure_collection(Space.TEXT, 64)
        store.ensure_collection(Space.VISUAL, 64)
        store.upsert(Space.VISUAL, np.full((2, 64), 0.2, dtype=np.float32),
                     [{"ref": "v0"}, {"ref": "v1"}])
    finally:
        store.close()

    _write(path, 1024, purge=[Space.TEXT])

    store = VectorStore.local(path)
    try:
        assert store.count(Space.VISUAL) == 2, "l'index visuel devait survivre"
        assert store.count(Space.TEXT) == 3
    finally:
        store.close()


def test_purging_a_path_that_holds_nothing_is_harmless(tmp_path):
    store = VectorStore.local(tmp_path / "neuf", purge=[Space.TEXT, Space.VISUAL])
    store.close()
