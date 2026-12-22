"""Phase 1 — PostgreSQL et MinIO derriere les coutures existantes.

Ces tests exigent les services de `docker/compose.infra.yaml`. Ils sont
ignores proprement quand ils ne repondent pas, pour que la suite reste
executable hors ligne : un test qui echoue faute de serveur ne dit rien sur
le code.

    docker compose -f docker/compose.infra.yaml up -d
    uv run pytest tests/test_phase1_infra.py -m infra
"""

from __future__ import annotations

import os
import uuid

import pytest

from maintidoc.contracts import Element
from maintidoc.contracts.common import ExtractionMethod, Modality
from maintidoc.ingestion.store import CorpusStore, DocumentRecord

pytestmark = pytest.mark.infra

DSN = os.environ.get(
    "MAINTIDOC_POSTGRES_DSN",
    "postgresql://maintidoc:maintidoc@127.0.0.1:5432/maintidoc",
)
MINIO_ENDPOINT = os.environ.get("MAINTIDOC_MINIO_ENDPOINT", "127.0.0.1:9000").removeprefix(
    "http://"
)
MINIO_KEY = os.environ.get("MAINTIDOC_MINIO_ACCESS_KEY", "maintidoc")
MINIO_SECRET = os.environ.get("MAINTIDOC_MINIO_SECRET_KEY", "maintidoc-secret")


def _element(document_id: str, element_id: str, page: int = 1) -> Element:
    return Element(
        document_id=document_id,
        document_version="v1",
        document_sha256="a" * 64,
        page=page,
        element_id=element_id,
        modality=Modality.TEXT,
        equipment_family="san",
        acl_groups=("groupe-a",),
        text="Voyant orange fixe : avertissement thermique.",
        extraction=ExtractionMethod.NATIVE,
    )


def _record(document_id: str, sha: str) -> DocumentRecord:
    return DocumentRecord(
        document_id=document_id,
        document_version="v1",
        corpus_version="test",
        source_path="corpus/raw/x.pdf",
        sha256=sha,
        page_count=3,
        element_counts={"text": 1},
    )


@pytest.fixture
def pg():
    psycopg = pytest.importorskip("psycopg")
    from maintidoc.ingestion.backends import PostgresMetadataStore

    try:
        psycopg.connect(DSN, connect_timeout=3).close()
    except Exception as exc:  # pragma: no cover - depends on the environment
        pytest.skip(f"PostgreSQL injoignable : {exc}")
    store = PostgresMetadataStore(DSN)
    yield store
    store.close()


@pytest.fixture
def minio_store():
    pytest.importorskip("minio")
    from maintidoc.ingestion.backends import MinioContentStore

    bucket = f"maintidoc-test-{uuid.uuid4().hex[:8]}"
    try:
        yield MinioContentStore(
            endpoint=MINIO_ENDPOINT,
            access_key=MINIO_KEY,
            secret_key=MINIO_SECRET,
            bucket=bucket,
        )
    except Exception as exc:  # pragma: no cover - depends on the environment
        pytest.skip(f"MinIO injoignable : {exc}")


# --- MinIO ---------------------------------------------------------------


def test_minio_roundtrip(minio_store):
    uri = minio_store.put(b"des octets de figure", extension="png")
    assert uri.startswith("minio://")
    assert minio_store.exists(uri)
    assert minio_store.get(uri) == b"des octets de figure"


def test_minio_is_content_addressed(minio_store):
    """Les memes octets donnent la meme URI : une figure reutilisee n'est
    stockee qu'une fois, quel que soit le nombre de documents qui la citent."""
    first = minio_store.put(b"identique", extension="png")
    second = minio_store.put(b"identique", extension="png")
    assert first == second
    assert minio_store.put(b"different", extension="png") != first


def test_minio_refuses_a_foreign_uri(minio_store):
    with pytest.raises(ValueError):
        minio_store.get("local://" + "a" * 64 + ".png")


# --- PostgreSQL ----------------------------------------------------------


def test_record_roundtrip(pg):
    doc = f"DOC-{uuid.uuid4().hex[:8]}"
    pg.save_record(_record(doc, "b" * 64))
    read = pg.record_for(doc)
    assert read is not None
    assert read.document_id == doc
    assert read.page_count == 3
    assert read.element_counts == {"text": 1}


def test_record_save_is_idempotent(pg):
    """Reecrire le meme document le met a jour, ne le duplique pas."""
    doc = f"DOC-{uuid.uuid4().hex[:8]}"
    pg.save_record(_record(doc, "c" * 64))
    pg.save_record(_record(doc, "c" * 64))
    assert len([r for r in pg.records() if r.document_id == doc]) == 1


def test_find_by_sha256(pg):
    doc = f"DOC-{uuid.uuid4().hex[:8]}"
    sha = uuid.uuid4().hex + uuid.uuid4().hex
    pg.save_record(_record(doc, sha))
    found = pg.find_by_sha256(sha)
    assert found is not None and found.document_id == doc


def test_elements_roundtrip_and_replace(pg):
    doc = f"DOC-{uuid.uuid4().hex[:8]}"
    pg.save_record(_record(doc, "d" * 64))
    pg.write_elements(doc, [_element(doc, "p1_text_01"), _element(doc, "p1_text_02")])
    assert len(pg.read_elements(doc)) == 2
    assert pg.has_elements(doc)

    # La reingestion remplace, elle n'ajoute pas.
    pg.write_elements(doc, [_element(doc, "p1_text_01")])
    assert len(pg.read_elements(doc)) == 1


def test_element_keeps_its_access_groups(pg):
    """Les groupes survivent a l'aller-retour : la phase 4 filtre dessus."""
    doc = f"DOC-{uuid.uuid4().hex[:8]}"
    pg.save_record(_record(doc, "e" * 64))
    pg.write_elements(doc, [_element(doc, "p1_text_01")])
    (element,) = pg.read_elements(doc)
    assert element.acl_groups == ("groupe-a",)
    assert element.readable_by(frozenset({"groupe-a"}))
    assert not element.readable_by(frozenset({"groupe-b"}))


def test_corpus_store_delegates_to_postgres(pg, tmp_path):
    """Injecte dans `CorpusStore`, le backend sert l'idempotence."""
    doc = f"DOC-{uuid.uuid4().hex[:8]}"
    sha = uuid.uuid4().hex + uuid.uuid4().hex
    store = CorpusStore(tmp_path / "derived", metadata=pg)

    assert not store.is_up_to_date(doc, sha)
    store.save_record(_record(doc, sha))
    store.write_elements(doc, [_element(doc, "p1_text_01")])
    assert store.is_up_to_date(doc, sha)
    # Des octets differents invalident l'entree, meme document.
    assert not store.is_up_to_date(doc, "f" * 64)
