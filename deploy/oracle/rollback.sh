#!/usr/bin/env bash
set -euo pipefail
echo "Safe rollback checklist:"
echo "1. Stop new jobs from Owner Admin -> Pause all automation."
echo "2. Checkout previous release commit: git checkout <previous-tag>"
echo "3. Rebuild: docker compose --env-file .env.production up -d --build"
echo "4. Restore DB only if schema incompatible: ./deploy/oracle/restore.sh backups/<timestamp>.sql.gz"
