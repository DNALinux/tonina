#!/usr/bin/env bash
# DNALinux production installer (Ubuntu/Debian).
#
# Run from the repository root with sudo:
#   sudo deploy/install.sh --domain dnalinux.example.org
#
# It installs packages, creates the venv, builds the SPA, applies migrations,
# installs systemd units and nginx, and starts the web/runtime services. It
# never overwrites an existing .env.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
TARGET_USER="${SUDO_USER:-$(id -un)}"
DOMAIN="${DNALINUX_DOMAIN:-_}"
PORT=8001
MAX_UPLOAD_MB=2048
SKIP_PACKAGES=0
SKIP_FRONTEND=0
NO_START=0
DRY_RUN=0
MCP_USER_ID=""
MCP_WORKSPACE_ID=""

usage() {
  cat <<'EOF'
Usage: sudo deploy/install.sh [options]

  --root PATH             Repository root (default: parent of this script)
  --user NAME             Service user (default: SUDO_USER or current user)
  --domain NAME           nginx server_name / allowed host (default: _)
  --port N                Django ASGI port behind nginx (default: 8001)
  --max-upload-mb N       nginx client_max_body_size (default: 2048)
  --skip-packages         Do not run apt-get
  --skip-frontend         Do not run npm ci / npm run build
  --no-start              Install and enable units but do not start them
  --dry-run               Print actions without changing the host
  --mcp-user-id ID        Print (and, if hermes exists, run) the MCP add command
  --mcp-workspace-id UUID Workspace UUID for the MCP registration
  -h, --help              Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --root) ROOT="$2"; shift 2 ;;
    --user) TARGET_USER="$2"; shift 2 ;;
    --domain) DOMAIN="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --max-upload-mb) MAX_UPLOAD_MB="$2"; shift 2 ;;
    --skip-packages) SKIP_PACKAGES=1; shift ;;
    --skip-frontend) SKIP_FRONTEND=1; shift ;;
    --no-start) NO_START=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --mcp-user-id) MCP_USER_ID="$2"; shift 2 ;;
    --mcp-workspace-id) MCP_WORKSPACE_ID="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage; exit 2 ;;
  esac
done

ROOT="$(cd "$ROOT" && pwd)"
if [[ ! -f "$ROOT/backend/manage.py" ]]; then
  echo "Not a DNALinux repository root: $ROOT" >&2
  exit 1
fi
if [[ ! -f "$ROOT/deploy/systemd/dnalinux-web.service" ]]; then
  echo "Missing deploy/systemd units under $ROOT" >&2
  exit 1
fi
if [[ $DRY_RUN -eq 0 && $EUID -ne 0 ]]; then
  echo "Run with sudo (or use --dry-run)." >&2
  exit 1
fi
if ! id "$TARGET_USER" >/dev/null 2>&1; then
  echo "User does not exist: $TARGET_USER" >&2
  exit 1
fi

run() {
  if [[ $DRY_RUN -eq 1 ]]; then
    printf '+'; printf ' %q' "$@"; printf '\n'
  else
    printf '+'; printf ' %q' "$@"; printf '\n'
    "$@"
  fi
}

render_unit() {
  local source="$1" target="$2"
  if [[ $DRY_RUN -eq 1 ]]; then
    echo "+ render $source -> $target"
    return
  fi
  sed \
    -e "s|__DNALINUX_USER__|$TARGET_USER|g" \
    -e "s|__DNALINUX_ROOT__|$ROOT|g" \
    -e "s|__DNALINUX_PORT__|$PORT|g" \
    "$source" >"$target"
}

render_nginx() {
  if [[ $DRY_RUN -eq 1 ]]; then
    echo "+ render nginx -> /etc/nginx/sites-available/dnalinux"
    return
  fi
  sed \
    -e "s|__DNALINUX_USER__|$TARGET_USER|g" \
    -e "s|__DNALINUX_ROOT__|$ROOT|g" \
    -e "s|__DNALINUX_PORT__|$PORT|g" \
    -e "s|__DNALINUX_DOMAIN__|$DOMAIN|g" \
    -e "s|__DNALINUX_MAX_UPLOAD_MB__|$MAX_UPLOAD_MB|g" \
    "$ROOT/deploy/nginx/dnalinux.conf" >/etc/nginx/sites-available/dnalinux
  ln -sfn /etc/nginx/sites-available/dnalinux /etc/nginx/sites-enabled/dnalinux
}

if [[ $SKIP_PACKAGES -eq 0 ]]; then
  run apt-get update
  run apt-get install -y podman nginx python3 python3-venv python3-pip nodejs npm sqlite3 rclone fuse3
fi

if [[ $DRY_RUN -eq 1 ]]; then
  echo "+ enable user_allow_other in /etc/fuse.conf"
elif [[ -f /etc/fuse.conf ]]; then
  if grep -q '^user_allow_other[[:space:]]*$' /etc/fuse.conf; then
    :
  elif grep -q '^#[[:space:]]*user_allow_other[[:space:]]*$' /etc/fuse.conf; then
    sed -i 's/^#[[:space:]]*user_allow_other[[:space:]]*$/user_allow_other/' /etc/fuse.conf
  else
    printf '\nuser_allow_other\n' >> /etc/fuse.conf
  fi
else
  printf 'user_allow_other\n' > /etc/fuse.conf
fi

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  run sudo -u "$TARGET_USER" python3 -m venv "$ROOT/.venv"
fi
run sudo -u "$TARGET_USER" "$ROOT/.venv/bin/pip" install --upgrade pip
run sudo -u "$TARGET_USER" "$ROOT/.venv/bin/pip" install -r "$ROOT/backend/requirements.txt"

if [[ ! -f "$ROOT/.env" ]]; then
  run cp "$ROOT/.env.example" "$ROOT/.env"
  if [[ $DRY_RUN -eq 0 ]]; then
    SECRET="$(openssl rand -hex 32)"
    sed -i "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$SECRET|" "$ROOT/.env"
    sed -i "s|^DJANGO_DEBUG=.*|DJANGO_DEBUG=false|" "$ROOT/.env"
    HOSTS="$DOMAIN,localhost,127.0.0.1"
    sed -i "s|^DJANGO_ALLOWED_HOSTS=.*|DJANGO_ALLOWED_HOSTS=$HOSTS|" "$ROOT/.env"
    chmod 600 "$ROOT/.env"
    chown "$TARGET_USER:$TARGET_USER" "$ROOT/.env"
  fi
  echo "Created .env. Set HERMES_API_SERVER_KEY in it."
  echo "Workspaces go in DNALinuxWorkspaces in the home folder of $TARGET_USER, unless you set DNALINUX_WORKSPACE_ROOT."
fi

if [[ $SKIP_FRONTEND -eq 0 ]]; then
  if command -v npm >/dev/null 2>&1; then
    run sudo -u "$TARGET_USER" bash -c "cd '$ROOT/frontend' && npm ci && npm run build"
  else
    echo "npm not found; skipping frontend build (nginx will serve frontend/dist)." >&2
  fi
fi

run sudo -u "$TARGET_USER" env DJANGO_SETTINGS_MODULE=config.settings \
  "$ROOT/.venv/bin/python" "$ROOT/backend/manage.py" migrate
run sudo -u "$TARGET_USER" env DJANGO_SETTINGS_MODULE=config.settings \
  "$ROOT/.venv/bin/python" "$ROOT/backend/manage.py" collectstatic --noinput
if [[ $DRY_RUN -eq 0 ]]; then
  # Ensure the service user owns what it writes at runtime.
  chown -R "$TARGET_USER:$TARGET_USER" "$ROOT/.venv" "$ROOT/backend" "$ROOT/frontend"
fi

if [[ $DRY_RUN -eq 0 ]]; then
  install -d /etc/systemd/system
fi
render_unit "$ROOT/deploy/systemd/dnalinux-web.service" /etc/systemd/system/dnalinux-web.service
render_unit "$ROOT/deploy/systemd/dnalinux-runtime.service" /etc/systemd/system/dnalinux-runtime.service
render_unit "$ROOT/deploy/systemd/dnalinux-figures.service" /etc/systemd/system/dnalinux-figures.service
render_unit "$ROOT/deploy/systemd/dnalinux-s3-mount.service" /etc/systemd/system/dnalinux-s3-mount.service
render_unit "$ROOT/deploy/systemd/dnalinux-maintenance.service" /etc/systemd/system/dnalinux-maintenance.service
render_unit "$ROOT/deploy/systemd/dnalinux-maintenance.timer" /etc/systemd/system/dnalinux-maintenance.timer

run systemctl daemon-reload
run systemctl enable dnalinux-web dnalinux-runtime dnalinux-figures dnalinux-s3-mount dnalinux-maintenance.timer
if [[ $NO_START -eq 0 ]]; then
  run systemctl restart dnalinux-web dnalinux-runtime dnalinux-figures dnalinux-s3-mount
  run systemctl start dnalinux-maintenance.timer
fi

render_nginx
run nginx -t
run systemctl reload nginx

if [[ -n "$MCP_USER_ID" && -n "$MCP_WORKSPACE_ID" ]]; then
  HERMES_BIN="$(command -v hermes || true)"
  if [[ -n "$HERMES_BIN" ]]; then
    run sudo -u "$TARGET_USER" "$HERMES_BIN" mcp add dnalinux \
      --command "$ROOT/.venv/bin/python" \
      --args "$ROOT/backend/manage.py" run_mcp_server \
             --user-id "$MCP_USER_ID" --workspace-id "$MCP_WORKSPACE_ID"
    echo "Set platform_toolsets.api_server: [dnalinux] and restart the Hermes gateway."
  else
    echo "hermes not on PATH; register the MCP server after installing Hermes:"
    echo "  hermes mcp add dnalinux --command $ROOT/.venv/bin/python --args $ROOT/backend/manage.py run_mcp_server --user-id $MCP_USER_ID --workspace-id $MCP_WORKSPACE_ID"
  fi
fi

cat <<EOF

DNALinux install steps complete.

Next:
  1. Review $ROOT/.env (HERMES_API_SERVER_KEY, DNALINUX_HTTPS, host/CSRF values).
  2. Create an admin user:
       sudo -u $TARGET_USER $ROOT/.venv/bin/python $ROOT/backend/manage.py createsuperuser
  3. Ensure rootless Podman works for $TARGET_USER:
       sudo -u $TARGET_USER podman run --rm hello-world
  4. If using HTTPS, add the TLS server block and set DNALINUX_HTTPS=true.
  5. Register/refresh the Hermes MCP server for the real user/workspace and set
     platform_toolsets.api_server: [dnalinux]; restart the gateway.
  6. Log in at http://$DOMAIN/ (or the configured host).

Services: dnalinux-web, dnalinux-runtime, dnalinux-figures, dnalinux-s3-mount, dnalinux-maintenance.timer, nginx.
Logs: journalctl -u dnalinux-web -u dnalinux-runtime -u dnalinux-figures -f
Backup: deploy/backup.sh
EOF
