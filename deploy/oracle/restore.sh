#!/usr/bin/env bash
set -euo pipefail
BACKUP_FILE="${1:?Usage: ./deploy/oracle/restore.sh backups/pg_shortspilot_YYYYMMDD_HHMMSS.sql.gz}"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
[ -f "$BACKUP_FILE" ] || { echo "Backup not found: $BACKUP_FILE" >&2; exit 1; }
gunzip -c "$BACKUP_FILE" | docker compose --env-file .env.production exec -T postgres psql -U "${POSTGRES_USER:-shortspilot}" "${POSTGRES_DB:-shortspilot}"
echo "Restore complete. Verifying table counts:"
docker compose --env-file .env.production exec -T postgres psql -U "${POSTGRES_USER:-shortspilot}" "${POSTGRES_DB:-shortspilot}" -c "SELECT 'users' AS tbl, COUNT(*) FROM users UNION ALL SELECT 'videos', COUNT(*) FROM videos UNION ALL SELECT 'upload_records', COUNT(*) FROM upload_records;"
