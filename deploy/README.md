# Deployment (planned — Phase 5)

The deployable units are a Phase 5 deliverable. This directory will hold:

- `dnalinux-web.service` — Django ASGI (single process) + Channels, behind nginx
- `dnalinux-runtime.service` — the Runtime Service management command
- `nginx/dnalinux.conf` — reverse proxy, static files, WebSocket upgrade
- `install.sh` — idempotent setup: packages, service user + linger, `.env`,
  migrations, static files, unit installation, smoke checks

The Hermes gateway is **not** hand-authored here. Install it with Hermes's own
installer under the service account:

```bash
hermes gateway install --start-now --start-on-login
```

or, for a dedicated system user:

```bash
hermes gateway install --system --run-as-user <service-user>
```

Current host state (Phase 0): Hermes runs as a **user** systemd service
(`~/.config/systemd/user/hermes-gateway.service`) with linger enabled. See
`../phase0-verification.md`.
