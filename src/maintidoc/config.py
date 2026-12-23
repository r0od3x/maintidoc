"""Runtime configuration.

All configuration, and every secret without exception, is read from the
environment at startup. Nothing here carries a real credential as a default,
and secrets use `SecretStr` so they cannot leak through `repr()`, logs or a
serialized settings dump.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


def _project_root() -> Path:
    """Racine du projet, surchargeable par l'environnement.

    `Path(__file__).parents[2]` donne la racine quand on execute depuis une
    copie de travail (`src/maintidoc/config.py`). **Une fois le paquet
    installe**, il donne `/usr/local/lib/python3.12`, et le corpus comme les
    prompts sont cherches a cote de l'interpreteur. L'image Docker etait donc
    incapable de trouver quoi que ce soit : « Corpus derive vide sous
    /usr/local/lib/python3.12/corpus/derived ».

    `MAINTIDOC_PROJECT_ROOT` permet de le dire explicitement — c'est ce que
    fait la composition.
    """
    declared = os.environ.get("MAINTIDOC_PROJECT_ROOT")
    return Path(declared).resolve() if declared else Path(__file__).resolve().parents[2]


PROJECT_ROOT = _project_root()
PROMPTS_DIR = PROJECT_ROOT / "prompts"
CORPUS_DIR = PROJECT_ROOT / "corpus"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_prefix="MAINTIDOC_",
        extra="ignore",
    )

    app_version: str = "0.1.0"

    # --- Models -----------------------------------------------------------
    # The prototype used `qwen3.8:27b`, which is not a real Ollama tag and is
    # not multimodal. The default below follows the brief (§3).
    vlm_model: str = "qwen2.5vl:7b"
    ollama_host: str = "http://127.0.0.1:11434"
    embedding_model: str = "BAAI/bge-m3"
    # Two towers sharing one space. The image tower is CLIP ViT-B/32; the text
    # tower is its multilingual counterpart, so a French question searches
    # images directly. The prototype's single English tower forced the
    # technician to retype their question in English.
    # Both Apache-2.0. `jinaai/jina-clip-v2` scores better but is CC-BY-NC-4.0.
    visual_encoder: str = "sentence-transformers/clip-ViT-B-32"
    visual_text_encoder: str = "sentence-transformers/clip-ViT-B-32-multilingual-v1"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    model_cache_dir: Path | None = None

    # --- OCR (phase 2) ----------------------------------------------------
    # Frequently installed outside PATH on Windows; leave empty to autodetect.
    tesseract_cmd: Path | None = None
    tessdata_dir: Path | None = None

    # --- Stores (phases 2-3) ---------------------------------------------
    qdrant_url: str = "http://127.0.0.1:6333"
    # Local mode by default: same engine, no server. The URL is used in phase 10.
    qdrant_path: Path = CORPUS_DIR / "derived" / "qdrant"
    qdrant_local: bool = True
    postgres_dsn: SecretStr = SecretStr("")
    minio_endpoint: str = "http://127.0.0.1:9000"
    minio_access_key: SecretStr = SecretStr("")
    minio_secret_key: SecretStr = SecretStr("")
    minio_bucket: str = "maintidoc"
    minio_secure: bool = False

    # --- Security (phases 6-8) -------------------------------------------
    jwt_secret: SecretStr = SecretStr("")
    approval_token_ttl_seconds: int = Field(default=900, ge=60, le=3600)

    # --- Budgets enforced in code (brief §9) ------------------------------
    max_mcp_calls: int = Field(default=3, ge=1)
    max_model_calls: int = Field(default=6, ge=1)
    max_processing_seconds: int = Field(default=60, ge=1)
    # 5500 plutot que 8500 : balayage de la phase 8 sur les 150 scenarios.
    # succes@5 identique (0,970) pour 7,85 elements par dossier au lieu de 13,
    # soit ~40 % de prompt en moins. Le prompt est le cout fixe de chaque
    # appel, et le verificateur en fait un par citation : l'economie se
    # multiplie. A 2000 caracteres en revanche succes@5 tombe a 0,756, donc la
    # marge est etroite — ce n'est pas un reglage a baisser au jugé.
    max_evidence_chars: int = Field(default=5500, ge=500)
    max_images: int = Field(default=1, ge=0)

    # --- Traceability -----------------------------------------------------
    corpus_version: str = "dev"
    index_version: str = "dev"

    prompts_dir: Path = PROMPTS_DIR


@lru_cache
def get_settings() -> Settings:
    """Cached singleton. Call `get_settings.cache_clear()` in tests."""
    return Settings()
