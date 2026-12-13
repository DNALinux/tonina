# Deployment (planned — Phase 5)

The deployable units are a Phase 5 deliverable. This directory will hold:

- `dnalinux-web.service` — Django ASGI (Daphne, single process) + Channels,
  behind nginx, including the `/ws/` WebSocket upgrade
- `dnalinux-runtime.service` — the Runtime Service (`manage.py run_runtime`)
- `nginx/dnalinux.conf` — reverse proxy, static files, WebSocket upgrade
- `install.sh` — idempotent setup: packages, service user + linger, `.env`
  (including `HERMES_API_SERVER_KEY`), migrations, static files, unit
  installation, Hermes gateway service/config, smoke checks

The installer must also apply the Hermes tool policy:

- Register the MCP server with the service user and default workspace:
  `hermes mcp add dnalinux --command <venv>/bin/python --args <repo>/backend/manage.py run_mcp_server --user-id <id> --workspace-id <uuid>`
- Set `platform_toolsets.api_server: [dnalinux]` and leave every built-in Hermes
  toolset disabled.
- Set `skills.platform_disabled.api_server` to the unreviewed skills (the
  deployment should derive it from `DNALINUX_ENABLED_SKILLS`).
- Restart the gateway and run the smoke checks (tools probe, a chat tool call).

The MCP server acts as one DNALinux user; multi-user deployment needs one
gateway/profile per user or an authenticated HTTP MCP transport (deferred with
multi-user hardening).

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
