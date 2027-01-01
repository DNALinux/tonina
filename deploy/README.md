# Deployment

Production packaging for a single-user DNALinux host (Ubuntu/Debian, systemd,
rootless Podman, nginx).

## Contents

```
deploy/
  install.sh                         idempotent installer
  backup.sh                          SQLite + workspace backup
  systemd/
    dnalinux-web.service             Django ASGI (Daphne) behind nginx
    dnalinux-runtime.service         Runtime Service (manage.py run_runtime)
    dnalinux-s3-mount.service        S3 mount manager (manage.py run_s3_mounts)
    dnalinux-maintenance.service     prune outbox/log tails
    dnalinux-maintenance.timer       daily maintenance
  nginx/dnalinux.conf                SPA/static/proxy/WebSocket config
```

The Hermes gateway is **not** hand-authored here. Install it with Hermes's own
installer (preferably under the service account):

```bash
hermes gateway install --start-now --start-on-login
# or, for a dedicated system user:
hermes gateway install --system --run-as-user <service-user>
```

## Install

```bash
sudo deploy/install.sh --domain dnalinux.example.org
```

Options: `--user`, `--port`, `--max-upload-mb`, `--skip-packages`,
`--skip-frontend`, `--no-start`, `--dry-run`, `--mcp-user-id`,
`--mcp-workspace-id`. The script:

1. installs `podman nginx python3 python3-venv python3-pip nodejs npm sqlite3 rclone fuse3` and enables `user_allow_other` in `/etc/fuse.conf`
2. creates `.venv`, installs requirements, creates `.env` if missing (generates
   `DJANGO_SECRET_KEY`, sets `DJANGO_DEBUG=false`, `DJANGO_ALLOWED_HOSTS`)
3. builds the SPA (`frontend/dist`)
4. migrates (loading `tool-catalog/tools.yaml`) and collects static files
5. installs/enables/starts the systemd units
6. installs the nginx site and reloads nginx

Then create the admin user and verify Podman:

```bash
sudo -u <user> <repo>/.venv/bin/python <repo>/backend/manage.py createsuperuser
sudo -u <user> podman run --rm hello-world
```

Review `.env` before starting production:

- `HERMES_API_SERVER_KEY` (from `~/.hermes/.env` `API_SERVER_KEY`)
- `DNALINUX_WORKSPACE_ROOT` (default: `DNALinuxWorkspaces` in the service user's
  home folder), `DNALINUX_DB_PATH`
- `DJANGO_ALLOWED_HOSTS`, `DNALINUX_CORS_ORIGINS`,
  `DNALINUX_CSRF_TRUSTED_ORIGINS`
- `DNALINUX_HTTPS=true` + TLS certificates (secure cookies/CSRF/HSTS/redirect)
- `DNALINUX_ENABLED_SKILLS`, runtime/catalog variables

The installer was validated with `--dry-run` and shell syntax checks, not
executed end-to-end on a clean host. Review it before running.

## Services and logs

```bash
systemctl status dnalinux-web dnalinux-runtime dnalinux-s3-mount nginx
journalctl -u dnalinux-web -u dnalinux-runtime -u dnalinux-s3-mount -f
journalctl -u dnalinux-maintenance
```

The Runtime Service executes one step at a time. Run exactly one instance; the
atomic step claim prevents duplicate execution, but multiple workers are not a
supported concurrency model in this MVP.

## HTTPS / TLS

`nginx/dnalinux.conf` ships HTTP on port 80. Add a `listen 443 ssl` server with
your certificate (certbot or your own), then set `DNALINUX_HTTPS=true` and the
host/CSRF values, and restart `dnalinux-web`. nginx already sends CSP, nosniff,
referrer, frame, and permissions headers.

## Hermes and MCP

1. Install/start the gateway.
2. Register the MCP server as the real DNALinux user:

   ```bash
   hermes mcp add dnalinux \
     --command <repo>/.venv/bin/python \
     --args <repo>/backend/manage.py run_mcp_server \
            --user-id <dnalinux-user-id> --workspace-id <workspace-uuid>
   ```

3. In `~/.hermes/config.yaml`:
   - `platform_toolsets.api_server: [dnalinux]`
   - keep all built-in Hermes toolsets disabled
   - skills are all enabled by default (`DNALINUX_ENABLED_SKILLS=*`). If you
     restrict to a comma-separated subset, mirror it in
     `skills.platform_disabled.api_server` (the complementary list)
4. `hermes gateway restart` and verify:
   - `hermes mcp get dnalinux --probe` lists 12 tools (including `write_text_file` and `list_skills`)
   - a web-chat request can call `list_tools` and `propose_analysis`

The MCP server acts as one configured user over stdio; multi-user deployment
needs one gateway/profile per user or an authenticated HTTP MCP transport.

### Restart the gateway after backend code updates

Hermes keeps its MCP child process alive, and that process imports the DNALinux
adapter/plan-builder code once. After deploying changes to `backend/` or the
catalog adapter contracts, restart the gateway so the MCP child reloads:

```bash
systemctl --user restart hermes-gateway   # or: hermes gateway restart
```

Reloading only the YAML catalog into the database does not require this, but
new adapter code does. A stale MCP process is visible as `catalog lists the
tool` while `propose_analysis` returns an `output_contract` error such as
`No output contract for adapter ...`. Verify with `ps` that the
`manage.py run_mcp_server` child started after the deployment.

## S3 workspace storage

Configure defaults in `.env` (`DNALINUX_S3_*`) or from **Settings → S3
Storage**. The `dnalinux-s3-mount` service mounts each workspace's prefix at
`s3/` using `rclone mount`. It requires `rclone`, `fuse3`, and
`user_allow_other` in `/etc/fuse.conf` (handled by `install.sh`). Leave access
keys unset to use the EC2 instance role.

## Backup and restore

```bash
deploy/backup.sh                 # writes backups/db-<ts>.sqlite3 + workspaces-<ts>.tgz
# schedule it, e.g. cron:
# 15 2 * * *  /path/to/repo/deploy/backup.sh /secure/backups
```

Run it as the service user. Each run also deletes its own backups older than 30
days from that folder.

Restore: stop `dnalinux-web`/`dnalinux-runtime`/`dnalinux-s3-mount`, restore the
SQLite file and the workspace tar into `DNALINUX_WORKSPACE_ROOT`, then start the
services. The backup excludes mounted `s3/` folders; S3 objects stay in the
bucket, and the S3 state file (`DNALINUX_S3_STATE_DIR`) is not included. Backups
contain user data; store them encrypted/off-host.

## Maintenance / retention

`dnalinux-maintenance.timer` runs daily:

```bash
manage.py prune_events --days 14 --logs-days 30
```

It deletes old outbox events and clears old run log tails. Provenance and
artifacts are retained.

## Upgrade

```bash
git pull
.venv/bin/pip install -r backend/requirements.txt
cd frontend && npm ci && npm run build && cd ..
cd backend && ../.venv/bin/python manage.py migrate
../.venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart dnalinux-web dnalinux-runtime dnalinux-s3-mount
```

After a tool-catalog change, run `manage.py load_tool_catalog` and restart the
Runtime Service. After publishing a rebuilt image, `manage.py check_image_digests`
shows the new digest to put in `tool-catalog/tools.yaml`. Re-run `hermes mcp get dnalinux --probe` after Hermes/MCP
config changes.

## Known limitations

See `../docs/known-limitations.md` and `../docs/security-review.md`. Notable:
single-user model, one MCP identity, sequential execution, workspace `0777`
during execution for root-image tools, no login rate limiting, and
operator-supplied TLS.
