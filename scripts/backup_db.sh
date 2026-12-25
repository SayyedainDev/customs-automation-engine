#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  cat <<'EOF'
Usage: scripts/backup_db.sh [DATABASE_URL]

Creates a compressed custom-format PostgreSQL dump in ./backups/.
Reads DATABASE_URL from the first argument or CUSTOMS_DATABASE_URL env var.
Never prints database credentials.
EOF
  exit 0
fi

RAW_URL="${1:-${CUSTOMS_DATABASE_URL:-}}"
if [[ -z "$RAW_URL" ]]; then
  echo "error: set CUSTOMS_DATABASE_URL or pass a PostgreSQL URL argument." >&2
  exit 1
fi

if ! command -v pg_dump >/dev/null 2>&1; then
  echo "error: pg_dump is not installed or not on PATH." >&2
  exit 1
fi

# Strip SQLAlchemy driver suffix (e.g. postgresql+psycopg:// -> postgresql://).
PG_URL="${RAW_URL/postgresql+psycopg:\/\//postgresql:\/\/}"
PG_URL="${PG_URL/postgres:\/\//postgresql:\/\/}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BACKUP_DIR="${REPO_ROOT}/backups"
mkdir -p "$BACKUP_DIR"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/cace_${STAMP}.dump"

pg_dump --format=custom --no-owner --no-acl --file="$OUT_FILE" "$PG_URL"
SIZE="$(wc -c < "$OUT_FILE" | tr -d ' ')"
echo "backup written: ${OUT_FILE} (${SIZE} bytes)"
