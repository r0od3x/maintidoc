"""Backends de la phase 1 : objets dans MinIO, metadonnees dans PostgreSQL.

Le cahier des charges (§3) impose PostgreSQL pour les metadonnees et MinIO pour
les fichiers. Les phases precedentes ecrivaient sur le systeme de fichiers
derriere deux coutures deja en place : le `Protocol` `ContentStore` et les
operations de registre de `CorpusStore`. Ce module les implemente sans
rien changer en amont.

Deux principes tenus ici :

* **L'URI reste opaque.** Un objet est designe par `minio://<sha256>.<ext>`,
  jamais par un chemin ni par un nom de seau. Changer de stockage ne doit pas
  reecrire les citations deja produites.
* **Les groupes d'acces sont une colonne, pas un detail du JSON.** La phase 4
  filtre avant de scorer ; le filtre doit pouvoir s'appuyer sur un index, et un
  `acl_groups` enfoui dans un document JSON ne s'indexe pas de la meme facon.

Les deux classes sont importables sans leurs dependances : l'import du pilote
a lieu dans `__init__`, pour que le reste du projet continue de fonctionner
sans `psycopg` ni `minio` installes.
"""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Iterator
from typing import Any

from maintidoc.contracts import Element
from maintidoc.ingestion.store import DocumentRecord

MINIO_SCHEME = "minio://"
DEFAULT_BUCKET = "maintidoc"


# --------------------------------------------------------------------------
# Objets binaires — MinIO
# --------------------------------------------------------------------------


class MinioContentStore:
    """Stockage objet adresse par le contenu, compatible `ContentStore`.

    La cle est le SHA-256 des octets, comme pour le stockage local : une figure
    reutilisee dans plusieurs documents n'est ecrite qu'une fois, et chaque
    occurrence garde sa propre provenance dans les metadonnees.
    """

    def __init__(
        self,
        *,
        endpoint: str = "localhost:9000",
        access_key: str,
        secret_key: str,
        bucket: str = DEFAULT_BUCKET,
        secure: bool = False,
    ) -> None:
        from minio import Minio

        self.bucket = bucket
        self.client = Minio(
            endpoint, access_key=access_key, secret_key=secret_key, secure=secure
        )
        if not self.client.bucket_exists(bucket):
            self.client.make_bucket(bucket)

    @staticmethod
    def _object_name(digest: str, extension: str) -> str:
        clean = extension.lstrip(".")
        return f"{digest[:2]}/{digest}.{clean}"

    def put(self, data: bytes, *, extension: str) -> str:
        digest = hashlib.sha256(data).hexdigest()
        name = self._object_name(digest, extension)
        uri = MINIO_SCHEME + digest + "." + extension.lstrip(".")
        if self.exists(uri):
            return uri
        self.client.put_object(self.bucket, name, io.BytesIO(data), length=len(data))
        return uri

    def _resolve(self, uri: str) -> str:
        if not uri.startswith(MINIO_SCHEME):
            raise ValueError(f"URI non geree par ce stockage : {uri}")
        digest, _, extension = uri[len(MINIO_SCHEME):].partition(".")
        return self._object_name(digest, extension)

    def get(self, uri: str) -> bytes:
        response = self.client.get_object(self.bucket, self._resolve(uri))
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def exists(self, uri: str) -> bool:
        from minio.error import S3Error

        try:
            self.client.stat_object(self.bucket, self._resolve(uri))
        except S3Error:
            return False
        return True


# --------------------------------------------------------------------------
# Metadonnees — PostgreSQL
# --------------------------------------------------------------------------


SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    document_id       TEXT PRIMARY KEY,
    document_version  TEXT        NOT NULL,
    corpus_version    TEXT        NOT NULL,
    source_path       TEXT        NOT NULL,
    sha256            CHAR(64)    NOT NULL,
    page_count        INTEGER     NOT NULL CHECK (page_count >= 1),
    element_counts    JSONB       NOT NULL DEFAULT '{}'::jsonb,
    ocr_applied       BOOLEAN     NOT NULL DEFAULT FALSE,
    ingested_at       TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS documents_sha256_idx ON documents (sha256);

-- Pas de cle etrangere vers `documents`, et c'est deliberé.
-- Le pipeline ecrit les elements PUIS l'enregistrement du document : cet
-- enregistrement est le **marqueur de validation**, ce qui fait qu'une
-- interruption en cours d'ingestion ne laisse jamais un document marque
-- comme traite alors qu'il ne l'est qu'a moitie (`is_up_to_date` exige les
-- deux). Une cle etrangere imposerait l'ordre inverse et detruirait cette
-- propriete. L'integrite est tenue par le pipeline, pas par le schema.
CREATE TABLE IF NOT EXISTS elements (
    document_id       TEXT        NOT NULL,
    element_id        TEXT        NOT NULL,
    page              INTEGER     NOT NULL CHECK (page >= 1),
    document_version  TEXT        NOT NULL,
    modality          TEXT        NOT NULL,
    equipment_family  TEXT        NOT NULL,
    acl_groups        TEXT[]      NOT NULL CHECK (cardinality(acl_groups) > 0),
    extraction        TEXT        NOT NULL,
    payload           JSONB       NOT NULL,
    PRIMARY KEY (document_id, element_id)
);

-- La phase 4 filtre sur les groupes AVANT de scorer : ce filtre doit porter
-- sur un index, pas sur un parcours complet.
CREATE INDEX IF NOT EXISTS elements_acl_idx    ON elements USING GIN (acl_groups);
CREATE INDEX IF NOT EXISTS elements_family_idx ON elements (equipment_family);
CREATE INDEX IF NOT EXISTS elements_doc_idx    ON elements (document_id, page);

-- Migration : retirer la cle etrangere d'une base creee avant cette decision.
ALTER TABLE elements DROP CONSTRAINT IF EXISTS elements_document_id_fkey;
"""


class PostgresMetadataStore:
    """Registre des documents et des elements, dans PostgreSQL.

    Interchangeable avec le registre JSON local : memes methodes, memes
    contrats Pydantic en entree et en sortie. Le JSON reste la reference pour
    les tests hors ligne.
    """

    def __init__(self, dsn: str) -> None:
        import psycopg

        self._psycopg = psycopg
        self.dsn = dsn
        self.connection = psycopg.connect(dsn, autocommit=True)
        with self.connection.cursor() as cursor:
            cursor.execute(SCHEMA)

    def close(self) -> None:
        self.connection.close()

    # --- documents ------------------------------------------------------

    @staticmethod
    def _to_record(row: tuple[Any, ...]) -> DocumentRecord:
        return DocumentRecord(
            document_id=row[0],
            document_version=row[1],
            corpus_version=row[2],
            source_path=row[3],
            sha256=row[4],
            page_count=row[5],
            element_counts=row[6] or {},
            ocr_applied=row[7],
            ingested_at=row[8],
        )

    _SELECT = (
        "SELECT document_id, document_version, corpus_version, source_path, "
        "sha256, page_count, element_counts, ocr_applied, ingested_at FROM documents"
    )

    def save_record(self, record: DocumentRecord) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO documents (document_id, document_version, corpus_version,
                                       source_path, sha256, page_count, element_counts,
                                       ocr_applied, ingested_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (document_id) DO UPDATE SET
                    document_version = EXCLUDED.document_version,
                    corpus_version   = EXCLUDED.corpus_version,
                    source_path      = EXCLUDED.source_path,
                    sha256           = EXCLUDED.sha256,
                    page_count       = EXCLUDED.page_count,
                    element_counts   = EXCLUDED.element_counts,
                    ocr_applied      = EXCLUDED.ocr_applied,
                    ingested_at      = EXCLUDED.ingested_at
                """,
                (
                    record.document_id,
                    record.document_version,
                    record.corpus_version,
                    record.source_path,
                    record.sha256,
                    record.page_count,
                    json.dumps(record.element_counts),
                    record.ocr_applied,
                    record.ingested_at,
                ),
            )

    def record_for(self, document_id: str) -> DocumentRecord | None:
        with self.connection.cursor() as cursor:
            cursor.execute(self._SELECT + " WHERE document_id = %s", (document_id,))
            row = cursor.fetchone()
        return self._to_record(row) if row else None

    def records(self) -> list[DocumentRecord]:
        with self.connection.cursor() as cursor:
            cursor.execute(self._SELECT + " ORDER BY document_id")
            return [self._to_record(r) for r in cursor.fetchall()]

    def find_by_sha256(self, sha256: str) -> DocumentRecord | None:
        with self.connection.cursor() as cursor:
            cursor.execute(self._SELECT + " WHERE sha256 = %s LIMIT 1", (sha256,))
            row = cursor.fetchone()
        return self._to_record(row) if row else None

    def has_elements(self, document_id: str) -> bool:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT 1 FROM elements WHERE document_id = %s LIMIT 1", (document_id,)
            )
            return cursor.fetchone() is not None

    # --- elements -------------------------------------------------------

    def write_elements(self, document_id: str, elements: list[Element]) -> None:
        """Remplace les elements du document. La reingestion ne duplique pas."""
        with self.connection.cursor() as cursor:
            cursor.execute("DELETE FROM elements WHERE document_id = %s", (document_id,))
            if not elements:
                return
            cursor.executemany(
                """
                INSERT INTO elements (document_id, element_id, page, document_version,
                                      modality, equipment_family, acl_groups,
                                      extraction, payload)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        e.document_id,
                        e.element_id,
                        e.page,
                        e.document_version,
                        e.modality.value,
                        e.equipment_family,
                        list(e.acl_groups),
                        e.extraction.value,
                        json.dumps(e.model_dump(mode="json")),
                    )
                    for e in elements
                ],
            )

    def read_elements(self, document_id: str) -> list[Element]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM elements WHERE document_id = %s "
                "ORDER BY page, element_id",
                (document_id,),
            )
            return [Element.model_validate(row[0]) for row in cursor.fetchall()]

    def iter_all_elements(self) -> Iterator[Element]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM elements ORDER BY document_id, page, element_id"
            )
            for row in cursor:
                yield Element.model_validate(row[0])


# --------------------------------------------------------------------------
# Fabrique
# --------------------------------------------------------------------------


def build_corpus_store(root, settings=None):
    """Construit un `CorpusStore` selon la configuration disponible.

    Regle : on ne bascule sur un service que s'il est **configure**. Un DSN
    vide ou une cle MinIO absente laisse le stockage local en place, ce qui
    garde la suite de tests hors ligne et evite qu'une variable oubliee fasse
    silencieusement ecrire ailleurs qu'on ne croit.
    """
    from maintidoc.config import get_settings
    from maintidoc.ingestion.store import CorpusStore

    settings = settings or get_settings()

    content = None
    access = settings.minio_access_key.get_secret_value()
    secret = settings.minio_secret_key.get_secret_value()
    if access and secret:
        endpoint = settings.minio_endpoint
        for prefix in ("http://", "https://"):
            if endpoint.startswith(prefix):
                endpoint = endpoint[len(prefix):]
        content = MinioContentStore(
            endpoint=endpoint,
            access_key=access,
            secret_key=secret,
            bucket=settings.minio_bucket,
            secure=settings.minio_secure,
        )

    metadata = None
    dsn = settings.postgres_dsn.get_secret_value()
    if dsn:
        metadata = PostgresMetadataStore(dsn)

    return CorpusStore(root, content=content, metadata=metadata)


def backend_summary(settings=None) -> dict[str, str]:
    """Ce qui sera reellement utilise — a afficher avant toute ingestion."""
    from maintidoc.config import get_settings

    settings = settings or get_settings()
    has_minio = bool(
        settings.minio_access_key.get_secret_value()
        and settings.minio_secret_key.get_secret_value()
    )
    return {
        "objets": f"MinIO {settings.minio_endpoint}" if has_minio else "fichiers locaux",
        "metadonnees": (
            "PostgreSQL" if settings.postgres_dsn.get_secret_value() else "JSON local"
        ),
    }
