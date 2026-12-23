#!/usr/bin/env bash
# Back up the DNALinux SQLite database and workspace tree.
#
# Usage: deploy/backup.sh [DEST_DIR]
# Environment: DNALINUX_DB_PATH, DNALINUX_WORKSPACE_ROOT (overridden by .env).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1090
  . "$ROOT/.env"
  set +a
fi

DEST="${1:-${BACKUP_DIR:-$ROOT/backups}}"
DB="${DNALINUX_DB_PATH:-$ROOT/backend/db.sqlite3}"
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
find "$DEST" -maxdepth 1 -type f -mtime +30 -delete
echo "Backup written to $DEST (db-$STAMP.sqlite3, workspaces-$STAMP.tgz)"
