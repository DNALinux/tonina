# Deployment (planned — Phase 5)

The deployable units are a Phase 5 deliverable. This directory will hold:

- `dnalinux-web.service` — Django ASGI (Daphne, single process) + Channels,
  behind nginx, including the `/ws/` WebSocket upgrade
- `dnalinux-runtime.service` — the Runtime Service management command (Phase 3)
- `nginx/dnalinux.conf` — reverse proxy, static files, WebSocket upgrade
- `install.sh` — idempotent setup: packages, service user + linger, `.env`
  (including `HERMES_API_SERVER_KEY`), migrations, static files, unit
  installation, Hermes gateway service/config, smoke checks

The installer must also apply the Hermes tool policy: set
`platform_toolsets.api_server` to the MCP-only selection (currently `no_mcp`;
Phase 4 uses the DNALinux MCP server name). Built-in Hermes toolsets must stay
disabled on the API-server platform so they cannot bypass Django authorization.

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
