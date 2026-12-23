"""Qdrant-backed vector store.

Two collections, because the text and visual spaces have different dimensions
and different models: `maintidoc_text` and `maintidoc_visual`.

Qdrant runs here in local mode — same engine, same API, no server. The URL form
is used in phase 10 under Docker. Keeping one client type means the code that
indexes and searches is identical in tests, on a laptop and in deployment.

Every point carries its access groups in the payload. That is what lets phase 4
filter *before* retrieval rather than fetching and then discarding: a result
the user may not read must never be scored, because its mere rank leaks the
existence and relevance of a document.
"""

from __future__ import annotations

import shutil
import warnings
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import numpy as np
from qdrant_client import QdrantClient, models

from maintidoc.contracts import Element

TEXT_COLLECTION = "maintidoc_text"
VISUAL_COLLECTION = "maintidoc_visual"


class Space(StrEnum):
    TEXT = "text"
    VISUAL = "visual"

    @property
    def collection(self) -> str:
        return TEXT_COLLECTION if self is Space.TEXT else VISUAL_COLLECTION


@dataclass(frozen=True, slots=True)
class SearchHit:
    """One scored candidate, with everything needed to cite it."""

    ref: str
    document_id: str
    page: int
    element_id: str
    modality: str
    score: float
    rank: int
    text: str | None = None
    image_uri: str | None = None
    figure_id: str | None = None
    equipment_family: str | None = None


def element_payload(element: Element, *, index_version: str, corpus_version: str) -> dict:
    """Payload stored beside a vector.

    `acl_groups` and `equipment_family` are filter keys. The rest is what a
    citation needs, so a hit can be rendered without a second round trip to
    the element store.
    """
    return {
        "ref": element.ref.ref,
        "document_id": element.document_id,
        "document_version": element.document_version,
        "page": element.page,
        "element_id": element.element_id,
        "modality": element.modality.value,
        "extraction": element.extraction.value,
        "equipment_family": element.equipment_family,
        "acl_groups": list(element.acl_groups),
        "figure_id": element.figure_id,
        "image_uri": element.image_uri,
        "text": element.text,
        "index_version": index_version,
        "corpus_version": corpus_version,
    }


def point_id(ref: str, space: Space) -> str:
    """Stable UUID derived from the element reference.

    Re-indexing the same element overwrites its point instead of adding a
    duplicate, so a reindex is idempotent just as ingestion is.
    """
    import uuid

    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"maintidoc/{space.value}/{ref}"))


def access_filter(
    groups: Iterable[str] | None = None,
    *,
    families: Iterable[str] | None = None,
    document_ids: Iterable[str] | None = None,
) -> models.Filter | None:
    """Pre-retrieval filter. Deny by default: no groups means no results."""
    conditions: list[models.Condition] = []
    if groups is not None:
        allowed = list(groups)
        if not allowed:
            # Match nothing rather than everything.
            return models.Filter(
                must=[models.HasIdCondition(has_id=[])]  # type: ignore[list-item]
            )
        conditions.append(
            models.FieldCondition(
                key="acl_groups", match=models.MatchAny(any=allowed)
            )
        )
    if families:
        conditions.append(
            models.FieldCondition(
                key="equipment_family", match=models.MatchAny(any=list(families))
            )
        )
    if document_ids:
        conditions.append(
            models.FieldCondition(
                key="document_id", match=models.MatchAny(any=list(document_ids))
            )
        )
    return models.Filter(must=conditions) if conditions else None


def _purge_local_collection(root: Path, space: Space) -> None:
    """Delete a local collection's storage from disk.

    `delete_collection()` is not enough in local mode. It drops the collection
    from `meta.json` but leaves `collection/<name>/storage.sqlite` where it
    was. Re-creating with a different dimension then produces a collection
    whose metadata says 1024 while its storage still holds 64-dimensional
    points; the next load builds an array from both and raises
    `inhomogeneous shape`, after which **the index cannot be opened at all**.

    That made `--recreate` worse than useless: `ensure_collection` refuses a
    dimension change and names `--recreate` as the remedy, so the message sent
    you to the one command that destroyed the index it was protecting.
    """
    directory = root / "collection" / space.collection
    if directory.exists():
        shutil.rmtree(directory)


class VectorStore:
    """Thin wrapper over Qdrant for the two MaintiDoc collections."""

    def __init__(self, client: QdrantClient) -> None:
        self.client = client

    @classmethod
    def local(cls, path: Path, *, purge: Sequence[Space] = ()) -> VectorStore:
        """On-disk local Qdrant. No server, same engine.

        `purge` removes a collection's storage **before** the client opens it,
        which is the only moment at which it can be removed: the client holds
        `storage.sqlite` open, and Windows will not unlink an open file.
        """
        path.mkdir(parents=True, exist_ok=True)
        for space in purge:
            _purge_local_collection(path, space)
        return cls(QdrantClient(path=str(path)))

    @classmethod
    def memory(cls) -> VectorStore:
        """In-process Qdrant, for tests."""
        return cls(QdrantClient(":memory:"))

    @classmethod
    def remote(cls, url: str, api_key: str | None = None) -> VectorStore:
        return cls(QdrantClient(url=url, api_key=api_key))

    # --- collections ------------------------------------------------------

    def ensure_collection(self, space: Space, dimension: int, *, recreate: bool = False) -> None:
        name = space.collection
        exists = self.client.collection_exists(name)
        if exists and recreate:
            self.client.delete_collection(name)
            exists = False
        if not exists:
            self.client.create_collection(
                collection_name=name,
                vectors_config=models.VectorParams(
                    size=dimension, distance=models.Distance.COSINE
                ),
            )
            # Indexing the filter keys keeps pre-filtering cheap as the corpus
            # grows. Local mode ignores them and says so on every call; the
            # indexes still matter for the server deployment of phase 10, so
            # they are declared here and the local-mode notice is silenced.
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", message=".*Payload indexes have no effect.*")
                for field, schema in (
                    ("acl_groups", models.PayloadSchemaType.KEYWORD),
                    ("equipment_family", models.PayloadSchemaType.KEYWORD),
                    ("document_id", models.PayloadSchemaType.KEYWORD),
                    ("modality", models.PayloadSchemaType.KEYWORD),
                ):
                    self.client.create_payload_index(
                        collection_name=name, field_name=field, field_schema=schema
                    )
            return

        info = self.client.get_collection(name)
        current = info.config.params.vectors.size  # type: ignore[union-attr]
        if current != dimension:
            raise ValueError(
                f"Collection {name} en {current} dimensions, modele en {dimension}. "
                f"Changer de modele impose une reindexation : relancer avec --recreate."
            )

    def count(self, space: Space) -> int:
        if not self.client.collection_exists(space.collection):
            return 0
        return self.client.count(space.collection, exact=True).count

    def indexed_documents(self, space: Space) -> dict[str, str]:
        """`document_id -> signature`, lu dans les charges utiles.

        La signature joint la version du document et une empreinte de ses
        listes d'acces : voir `coherence.signature`, et la raison pour
        laquelle la version seule ne suffisait pas.

        Sert la detection de divergence du defaut 7. Parcourt la collection en
        ne demandant que deux champs de charge utile et **aucun vecteur** : sur
        les 351 points de ce corpus l'appel coute quelques millisecondes, ce
        qui le rend acceptable au demarrage de la chaine.

        Un document dont les elements porteraient deux versions — un index
        reindexe a moitie — rend la plus grande, de sorte qu'une reindexation
        interrompue se signale comme une divergence et non comme un etat sain.
        """
        from maintidoc.retrieval.coherence import signature

        if not self.client.collection_exists(space.collection):
            return {}
        releve: dict[str, str] = {}
        offset = None
        while True:
            points, offset = self.client.scroll(
                collection_name=space.collection,
                limit=256,
                with_payload=["document_id", "document_version", "acl_groups"],
                with_vectors=False,
                offset=offset,
            )
            for point in points:
                payload = point.payload or {}
                document = payload.get("document_id")
                version = payload.get("document_version")
                if not document or not version:
                    continue
                empreinte = signature(str(version), payload.get("acl_groups") or [])
                known = releve.get(document)
                if known is None or empreinte > known:
                    releve[document] = empreinte
            if offset is None:
                break
        return releve

    # --- writing ----------------------------------------------------------

    def upsert(
        self, space: Space, vectors: np.ndarray, payloads: Sequence[dict]
    ) -> int:
        if len(payloads) == 0:
            return 0
        points = [
            models.PointStruct(
                id=point_id(payload["ref"], space),
                vector=[float(value) for value in vector],
                payload=dict(payload),
            )
            for vector, payload in zip(vectors, payloads, strict=True)
        ]
        self.client.upsert(collection_name=space.collection, points=points, wait=True)
        return len(points)

    def delete_document(self, space: Space, document_id: str) -> None:
        if not self.client.collection_exists(space.collection):
            return
        self.client.delete(
            collection_name=space.collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="document_id", match=models.MatchValue(value=document_id)
                        )
                    ]
                )
            ),
            wait=True,
        )

    # --- reading ----------------------------------------------------------

    def search(
        self,
        space: Space,
        vector: np.ndarray,
        *,
        limit: int = 10,
        query_filter: models.Filter | None = None,
    ) -> list[SearchHit]:
        if not self.client.collection_exists(space.collection):
            return []
        found = self.client.query_points(
            collection_name=space.collection,
            query=[float(value) for value in vector],
            limit=limit,
            query_filter=query_filter,
            with_payload=True,
        ).points
        hits: list[SearchHit] = []
        for rank, point in enumerate(found, start=1):
            payload: dict[str, Any] = point.payload or {}
            hits.append(
                SearchHit(
                    ref=payload.get("ref", ""),
                    document_id=payload.get("document_id", ""),
                    page=int(payload.get("page", 0)),
                    element_id=payload.get("element_id", ""),
                    modality=payload.get("modality", ""),
                    score=float(point.score),
                    rank=rank,
                    text=payload.get("text"),
                    image_uri=payload.get("image_uri"),
                    figure_id=payload.get("figure_id"),
                    equipment_family=payload.get("equipment_family"),
                )
            )
        return hits

    def close(self) -> None:
        self.client.close()
