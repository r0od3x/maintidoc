# MaintiDoc — image applicative (interface + chaine de recherche).
#
# CONSTRUITE ET LANCEE. L'avertissement precedent disait « jamais construite » :
# la virtualisation a ete activee dans le BIOS, et l'image est desormais batie
# (3,67 Go) et demarree dans la composition, interface Streamlit repondant 200
# sur son point de sante, Qdrant et PostgreSQL joignables depuis le conteneur.
#
# Construction :
#   docker compose build app

FROM python:3.12-slim AS base

# Tesseract est un binaire systeme, pas une dependance Python : `pytesseract`
# n'est qu'un pont vers lui. L'oublier donne une ingestion qui demarre puis
# echoue sur la premiere page scannee.
RUN apt-get update && apt-get install --no-install-recommends -y \
        tesseract-ocr tesseract-ocr-fra \
        libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/cache/hf

WORKDIR /app

# Les metadonnees d'abord : la couche des dependances ne se reconstruit pas
# quand seul le code change.
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[retrieval,embeddings,ingestion,ui,agent,mcp]"

# Le corpus et les index derives sont montes, pas copies : ils pesent plus que
# l'image et changent a chaque ingestion.
VOLUME ["/app/corpus", "/cache/hf"]

EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8501/_stcore/health').read()==b'ok' else 1)"

CMD ["streamlit", "run", "src/maintidoc/ui/app.py", \
     "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
