# MaintiDoc — image applicative (interface + chaine de recherche).
#
# NON VERIFIEE : la virtualisation materielle est desactivee dans le BIOS de la
# machine de developpement, Docker Desktop ne demarre donc pas. Ce fichier est
# ecrit d'apres la documentation et la composition reelle du projet, mais il
# n'a jamais ete construit. Le declarer « fait » sans l'avoir lance serait la
# meme faute que l'« exit code 0 » de la phase 2, qui venait du shell et non du
# programme.
#
# Construction (une fois la virtualisation activee) :
#   docker build -t maintidoc:dev .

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
