#!/usr/bin/env bash
# Scheduled PostgreSQL backup + rotation (never deletes media blindly; optional rclone off-server sync)
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
BACKUP_DIR="$ROOT_DIR/backups"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
TS="$(date -u +%Y%m%d_%H%M%S)"
OUT="$BACKUP_DIR/pg_shortspilot_${TS}.sql.gz"
docker compose --env-file .env.production exec -T postgres pg_dump -U "${POSTGRES_USER:-shortspilot}" "${POSTGRES_DB:-shortspilot}" | gzip > "$OUT"
chmod 600 "$OUT"
echo "Saved backup: $OUT"
# Keep last 14 backups
ls -1t "$BACKUP_DIR"/pg_shortspilot_*.sql.gz 2>/dev/null | tail -n +15 | xargs -r rm -f
# Optional off-server copy when operator configures RCLONE_REMOTE
if [ -n "${RCLONE_REMOTE:-}" ] && command -v rclone >/dev/null 2>&1; then
  rclone copy "$OUT" "$RCLONE_REMOTE/shortspilot-backups/"
fi
