#!/usr/bin/env bash
set -euo pipefail

E2E_DIR="$(cd "$(dirname "$0")" && pwd)"
FRONTEND_DIR="$(cd "$E2E_DIR/.." && pwd)"
ROOT="$(cd "$FRONTEND_DIR/.." && pwd)"
TMP=/tmp/dnalinux-e2e

rm -rf "$TMP"
mkdir -p "$TMP/workspaces"

export DNALINUX_DB_PATH="$TMP/db.sqlite3"
export DNALINUX_WORKSPACE_ROOT="$TMP/workspaces"
export DNALINUX_CATALOG_PATH="$ROOT/tool-catalog/tools.yaml"
export HERMES_API_URL="http://127.0.0.1:8650"
export HERMES_API_SERVER_KEY="e2e-key"
export HERMES_CHAT_MODEL="hermes-agent"
export DJANGO_DEBUG="true"
export DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1"

cd "$ROOT/backend"
"$ROOT/.venv/bin/python" manage.py migrate --noinput >/dev/null
"$ROOT/.venv/bin/python" manage.py shell <"$E2E_DIR/seed_backend.py" >/dev/null
exec "$ROOT/.venv/bin/python" manage.py runserver 127.0.0.1:8000 --noreload
