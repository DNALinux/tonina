# Security review — DNALinux MVP

**Date:** 2026-12-13
**Scope:** the application in this repository (Django API, Channels, React SPA,
Runtime Service, MCP server, Hermes and Podman integration, deployment units).

## Controls in place

**Authentication, sessions, CSRF**
- Django session authentication for REST and WebSockets; login/logout/password
  change via Django auth.
- CSRF protection on unsafe REST requests; the SPA fetches and echoes the CSRF
  token. `SameSite=Lax`, `HttpOnly` sessions; secure cookies when HTTPS is on.
- WebSocket origins are validated against `CSRF_TRUSTED_ORIGINS` plus
  `ALLOWED_HOSTS`-derived origins; chat/runs sockets require an authenticated
  session and workspace ownership.

**Authorization**
- Every workspace, file, conversation, plan, run, artifact, and tool operation
  is scoped to the authenticated owner. Cross-workspace IDs return 404.
- The MCP server runs as one configured DNALinux user and re-authorizes every
  workspace/plan/run per call; it cannot reach another user's objects.
- Plan approval is backend-only; the agent and `start_analysis` cannot approve
  or start a run.

**Automatic replies after a run**
- When a run from a chat ends, the assistant answers a report about it without a
  new message from the user. The report holds logs and file names, which can
  contain text from the data, so it is marked as data and not instructions, and
  the assistant is told to only read and report.
- That is an instruction, not an enforced limit: in this turn the assistant has
  the same tools as in any other, including writing and downloading workspace
  files. It still cannot approve or start a run.
- The report has no host paths. Each run gets one reply, and a corrected plan
  that it proposes needs the user's approval, so replies cannot start a loop.

**Plans and server-owned fields**
- Plans are built from the allowlist (`goal`, step id, `tool_version_id`,
  `parameters`, `inputs`); images, digests, output paths, display names, slot
  names, and unknown fields are stripped and logged.
- Parameters are validated against the catalog JSON Schema; references resolve
  to authoritative `file_id` identities and declared output groups.
- Approval re-resolves every input file (existence, path, size) and rejects
  stale plans.

**Workspace and filesystem isolation**
- Server-side, symlink-safe path resolution; absolute paths, `..`, control
  characters, and symlink escapes are rejected. Host paths are never returned.
- Uploads stream to disk with a configurable size limit; file names are
  sanitized; duplicate names get a suffix.
- Previews are bounded text; HTML is downloaded or shown as text, never executed
  same-origin.

**Container execution**
- Rootless Podman only; argv arrays, never shell strings.
- Workspace-only bind mount (`:rw`), `--userns=keep-id`, `--cap-drop ALL`,
  `no-new-privileges`, PID/memory/CPU/wall-time limits, network off unless the
  catalog opts in. No container-engine socket is mounted.
- Images are pinned to catalog digests, architecture-checked, and the resolved
  digest is verified before execution; a mismatch refuses to run.
- Outputs are validated by adapters (markers, JSON, BAM/BGZF magic,
  `samtools quickcheck`, BAI magic). Exit code zero alone is not success.
- Host paths are redacted from runtime error messages and log lines.

**Secrets**
- `DJANGO_SECRET_KEY`, `HERMES_API_SERVER_KEY`, and database paths live in
  `.env`/Hermes home, not the DB or browser. The inference status endpoint
  returns reachability/model metadata only, never the key.
- Optional S3 credentials also default from `.env`; UI overrides are stored in
  a mode-0600 host state file under `DNALINUX_S3_STATE_DIR`, never in the DB.
  The S3 API is write-only for keys, returns only `secret_configured` and the
  credential mode, and sanitizes rclone errors/logs. When keys are absent,
  rclone uses the EC2 instance role.
- Tool containers receive no credentials; the MCP server has no Podman access.
- `.env` is git-ignored and installed with mode 600.

**Direct URL fetch/download**
- The assistant can fetch public web pages and download public http(s) files
  directly into the workspace without a plan or confirmation prompt.
- Actual TCP peers are checked after connection so private, loopback,
  link-local, multicast and other non-public addresses cannot be reached even
  through DNS rebinding; redirects are revalidated and credentials in URLs are
  refused. Downloads are streamed with a configurable byte cap and saved as
  untrusted workspace data; fetched text is labelled untrusted and is never
  executed.

**Authored BioFigure workflows (opt-in)**
- These execute submitted generated plotting code automatically, outside the
  catalog. Submission seals a revision (file, input, image and limit hashes)
  and the isolated worker runs and publishes it without a user approval step.
- The worker gets no workspace mount, no network, a read-only root, a
  read-only input snapshot and only a fresh disposable `/ftmp` output volume.
  Limits cover CPU, memory, PIDs, wall time, file size/count and total output.
- Only allowlisted regular PNG/PDF/JSON/YAML/text outputs are imported into app
  storage; publication copies those files, source and provenance automatically.
  Generated receipts are labelled untrusted diagnostics.
- The assistant can author, validate and submit drafts, which queue the worker;
  it cannot construct container arguments directly. The feature is disabled by
  default and requires a pinned image digest.

**S3 FUSE mounts**
- `rclone mount` runs as the service user and mounts each workspace prefix at
  `s3/`; tool containers receive the mount (not the rclone config). Because
  root-image containers map to a subuid, the mount uses `allow-other` with
  `file-perms 0666`/`dir-perms 0777`, matching the existing relaxed workspace
  permission model on a single-user host. `/etc/fuse.conf` must allow
  `user_allow_other`.
- Operations under `s3/` are rejected with 503 when the mount is inactive, and
  the mount point itself cannot be deleted or renamed. Deleting a workspace
  unmounts first and never deletes bucket objects; backups exclude `s3/`.

**Production headers/deployment**
- Django: `SECURE_CONTENT_TYPE_NOSNIFF`, `Referrer-Policy: same-origin`,
  `X-Frame-Options: DENY`, `Cross-Origin-Opener-Policy: same-origin`, HSTS under
  HTTPS (include-subdomains/preload configurable), secure cookies, SSL redirect
  behind the proxy.
- nginx: SPA/static serving, TLS-ready proxy config, WebSocket upgrade,
  `server_tokens off`, CSP, `Permissions-Policy`, upload-size cap.
- systemd: non-root service user, `PrivateTmp`, restart policies; the Runtime
  Service is a separate process. The web service also sets `NoNewPrivileges`.
  The runtime and figures services do not: rootless Podman needs the setuid
  `newuidmap`/`newgidmap` helpers to create its user namespace. If either
  service were compromised, it could run setuid programs such as `sudo`, so the
  service user should not have sudo rights where that can be avoided. Tool and
  figure containers still run with `no-new-privileges`.

**Supply chain / dependencies**
- Tool images are digest-pinned. `pip-audit -r backend/requirements.txt` reports
  **no known vulnerabilities** (DRF upgraded to 3.18.3 to clear 2026 CVEs);
  `npm audit --omit=dev` reports **0 vulnerabilities**.
- `manage.py check --deploy --tag security` is clean under HTTPS.

## Verification performed

```bash
DJANGO_DEBUG=false DJANGO_SECRET_KEY=... DJANGO_ALLOWED_HOSTS=example \
  DNALINUX_HTTPS=true .venv/bin/python backend/manage.py check --deploy --tag security
.venv/bin/pip-audit -r backend/requirements.txt
cd frontend && npm audit --omit=dev
.venv/bin/python -m pytest            # 99 tests
cd frontend && npm test               # 15 tests
cd frontend && npm run e2e            # 3 Playwright tests
deploy/install.sh --dry-run --skip-packages --skip-frontend
```

## Residual risks / accepted limitations

1. **Workspace permissions during execution.** The Runtime Service makes the
   workspace root and output directories writable (`0777`) so root-image tools
   can write under `--userns=keep-id`. On a single-user host this is local
   exposure only; deploy with a dedicated service user. Multi-user hardening is
   deferred.
2. **MCP server identity.** One MCP server acts as one configured DNALinux user
   over stdio; the OS-user boundary is the transport security. Multi-user needs
   per-user gateways/profiles or an authenticated HTTP MCP transport.
3. **No login rate limiting / brute-force throttling.** Add nginx `limit_req`
   or a Django throttle in a multi-user deployment.
4. **Local inference services.** Hermes and Ollama bind loopback and are trusted
   host components; keep them firewalled from remote access.
5. **Tool image trust.** Digests pin content, but images are not signed or
   vulnerability-scanned in this MVP; treat the `dnalinux` namespace as trusted
   and re-review before catalog updates.
6. **No antivirus/content scanning.** Uploaded research files are assumed
   user-controlled and are never executed by the web process.
7. **Logs contain user/tool output.** Retention is bounded (14-day outbox,
   30-day log tails by default) but logs may contain biological data; protect
   journald and backups accordingly.
8. **CSP is applied by nginx only.** Django dev responses have no CSP; production
   must go through nginx/TLS.
9. **SQLite single-writer.** A single ASGI process and sequential Runtime Service
   are intentional; a hostile authenticated user can still consume resources.
10. **Image/tool availability.** Catalog operations execute only reviewed image
    code. The opt-in authored-figure worker executes submitted generated code
    automatically inside the isolated boundary above; arbitrary skill/workspace
    code is never executed.
