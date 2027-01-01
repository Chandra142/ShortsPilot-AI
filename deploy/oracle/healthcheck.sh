#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
docker compose --env-file .env.production ps
curl -fsS http://127.0.0.1/api/health
echo ""
df -h / | tail -n 1
