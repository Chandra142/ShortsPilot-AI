#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
./deploy/oracle/backup.sh
git pull --ff-only || true
docker compose --env-file .env.production build api worker scheduler frontend
docker compose --env-file .env.production run --rm api alembic upgrade head
docker compose --env-file .env.production up -d
./deploy/oracle/healthcheck.sh
