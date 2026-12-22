#!/usr/bin/env bash
# Phase 1 — les quatre preuves d'execution, dans l'ordre du critere
# d'acceptation. A lancer une fois les services demarres.
#
#   bash scripts/phase1_verify.sh
set -uo pipefail

DOCKER="/c/Program Files/Docker/Docker/resources/bin/docker.exe"
COMPOSE=(docker compose -f docker/compose.infra.yaml)
OUT="docs/preuves/01_execution.log"

export MAINTIDOC_POSTGRES_DSN="postgresql://maintidoc:maintidoc@127.0.0.1:5432/maintidoc"
export MAINTIDOC_MINIO_ENDPOINT="127.0.0.1:9000"
export MAINTIDOC_MINIO_ACCESS_KEY="maintidoc"
export MAINTIDOC_MINIO_SECRET_KEY="maintidoc-secret"
export MAINTIDOC_QDRANT_LOCAL="false"
export MAINTIDOC_QDRANT_URL="http://127.0.0.1:6333"

say() { printf '\n========== %s ==========\n' "$1" | tee -a "$OUT"; }
run() { printf '$ %s\n' "$*" | tee -a "$OUT"; "$@" 2>&1 | tee -a "$OUT"; }

: > "$OUT"
printf 'Phase 1 — preuves d execution — %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" | tee -a "$OUT"

say "0. Services"
run "$DOCKER" compose -f docker/compose.infra.yaml up -d
sleep 20
run "$DOCKER" compose -f docker/compose.infra.yaml ps

say "1. Les trois services repondent"
run "$DOCKER" exec maintidoc-infra-postgres-1 pg_isready -U maintidoc
run curl -s -o /dev/null -w 'qdrant HTTP %{http_code}\n' http://127.0.0.1:6333/healthz
run curl -s -o /dev/null -w 'minio  HTTP %{http_code}\n' http://127.0.0.1:9000/minio/health/live

say "2. Backends vus par l application"
run uv run python -m maintidoc.ingestion stats

say "3. Ingestion vers PostgreSQL et MinIO"
run uv run python -m maintidoc.ingestion ingest --force

say "4. Second passage — idempotence contre les vrais services"
run uv run python -m maintidoc.ingestion ingest

say "5. Contenu reellement ecrit dans PostgreSQL"
run "$DOCKER" exec maintidoc-infra-postgres-1 psql -U maintidoc -d maintidoc -c \
  "SELECT count(*) AS documents FROM documents;"
run "$DOCKER" exec maintidoc-infra-postgres-1 psql -U maintidoc -d maintidoc -c \
  "SELECT count(*) AS elements, count(DISTINCT document_id) AS docs FROM elements;"
run "$DOCKER" exec maintidoc-infra-postgres-1 psql -U maintidoc -d maintidoc -c \
  "SELECT equipment_family, count(*) FROM elements GROUP BY 1 ORDER BY 1;"
run "$DOCKER" exec maintidoc-infra-postgres-1 psql -U maintidoc -d maintidoc -c \
  "SELECT unnest(acl_groups) AS groupe, count(*) FROM elements GROUP BY 1 ORDER BY 1;"

say "6. Index Qdrant en mode serveur"
run uv run python -m maintidoc.retrieval --fake build
run uv run python -m maintidoc.retrieval --fake stats

say "7. Persistance apres redemarrage des trois services"
run "$DOCKER" compose -f docker/compose.infra.yaml restart
sleep 25
run uv run python -m maintidoc.ingestion stats
run uv run python -m maintidoc.retrieval --fake stats
run "$DOCKER" exec maintidoc-infra-postgres-1 psql -U maintidoc -d maintidoc -c \
  "SELECT count(*) AS elements_apres_redemarrage FROM elements;"

say "8. Suite de tests infra contre les vrais services"
run uv run pytest tests/test_phase1_infra.py -q -m infra

say "FIN"
printf '\nJournal complet : %s\n' "$OUT"
