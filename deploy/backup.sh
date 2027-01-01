#!/usr/bin/env bash
# Back up the DNALinux SQLite database and workspace tree.
#
# Usage: deploy/backup.sh [DEST_DIR]
# Environment: DNALINUX_DB_PATH, DNALINUX_WORKSPACE_ROOT (overridden by .env).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# Print a setting from .env. Do not run .env as a script: the app allows values
# with spaces, and bash would run part of them as a command.
env_value() {
  local value
  [[ -f "$ROOT/.env" ]] || return 0
  value="$(sed -n "s/^$1=//p" "$ROOT/.env" | tail -n 1)"
  value="${value%$'\r'}"
  if [[ "$value" =~ ^\"(.*)\"$ || "$value" =~ ^\'(.*)\'$ ]]; then
    value="${BASH_REMATCH[1]}"
  fi
  printf '%s' "${value/#\~\//$HOME/}"
}

for name in DNALINUX_DB_PATH DNALINUX_WORKSPACE_ROOT BACKUP_DIR; do
  value="$(env_value "$name")"
  if [[ -n "$value" ]]; then
    printf -v "$name" '%s' "$value"
  fi
done

DEST="${1:-${BACKUP_DIR:-$ROOT/backups}}"
DB="${DNALINUX_DB_PATH:-db.sqlite3}"
# Like the app, look for a relative database path in backend/.
[[ "$DB" == /* ]] || DB="$ROOT/backend/$DB"
WORKSPACES="${DNALINUX_WORKSPACE_ROOT:-$HOME/DNALinuxWorkspaces}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

command -v sqlite3 >/dev/null || { echo "sqlite3 is required." >&2; exit 1; }
[[ -f "$DB" ]] || { echo "Database not found: $DB" >&2; exit 1; }
[[ -d "$WORKSPACES" ]] || { echo "Workspace root not found: $WORKSPACES" >&2; exit 1; }

mkdir -p "$DEST"
sqlite3 "$DB" ".backup '$DEST/db-$STAMP.sqlite3'"
# Never traverse mounted S3 folders; S3 objects live in the bucket.
tar -C "$(dirname "$WORKSPACES")" --one-file-system \
  --exclude='*/s3' --exclude='*/s3/*' \
  -czf "$DEST/workspaces-$STAMP.tgz" "$(basename "$WORKSPACES")"
# Delete old backups only; the folder can hold other files.
find "$DEST" -maxdepth 1 -type f -mtime +30 \
  \( -name 'db-*.sqlite3' -o -name 'workspaces-*.tgz' \) -delete
echo "Backup written to $DEST (db-$STAMP.sqlite3, workspaces-$STAMP.tgz)"
