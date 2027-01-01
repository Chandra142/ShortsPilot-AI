#!/usr/bin/env bash
# Pre-deployment safety check for ShortsPilot AI production deployments
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT_DIR/.env.production"

[ -f "$ENV_FILE" ] || { echo "FAIL: .env.production missing (copy from .env.production.example)." >&2; exit 1; }

check_no_placeholder() {
  local key="$1"
  local val
  val="$(grep -E "^${key}=" "$ENV_FILE" | head -n1 | cut -d= -f2- || true)"
  if [ -z "$val" ] || [[ "$val" == *"CHANGE_ME"* ]] || [[ "$val" == *"YOUR_DOMAIN"* ]]; then
    echo "FAIL: $key is empty or still uses placeholder value." >&2
    exit 1
  fi
}

check_no_placeholder "POSTGRES_PASSWORD"
check_no_placeholder "APP_SECRET_KEY"
check_no_placeholder "CREDENTIALS_ENCRYPTION_KEY"
check_no_placeholder "PUBLIC_APP_URL"

# Warn if ALLOW_PAID_API is not false
if grep -qiE "^ALLOW_PAID_API=true" "$ENV_FILE"; then
  echo "WARN: ALLOW_PAID_API=true — confirm billing protection manually!" >&2
fi

# Check free disk space (>= 5 GB minimum)
FREE_KB="$(df -Pk "$ROOT_DIR" | awk 'NR==2 {print $4}')"
if [ "${FREE_KB:-0}" -lt 5242880 ]; then
  echo "FAIL: Less than 5 GB free disk space." >&2
  exit 1
fi

echo "PRECHECK PASS: .env.production valid, disk OK, zero placeholders."
