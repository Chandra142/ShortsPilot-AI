#!/usr/bin/env bash
# Build, migrate PostgreSQL, and start ShortsPilot AI production stack
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

if [ ! -f ".env.production" ]; then
  echo "ERROR: Create .env.production first (copy from .env.production.example and set strong secrets)." >&2
  exit 1
fi
./deploy/oracle/precheck.sh

docker compose --env-file .env.production build
docker compose --env-file .env.production up -d postgres
echo "Waiting for PostgreSQL..."
sleep 6
docker compose --env-file .env.production run --rm api alembic upgrade head
docker compose --env-file .env.production up -d
./deploy/oracle/healthcheck.sh
echo "Deployment complete. Run first admin init once:"
echo "  docker compose --env-file .env.production exec api python -m backend.bootstrap_admin --email YOU@DOMAIN"
