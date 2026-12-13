# Phase 5 — Production readiness (status)

**Date:** 2026-12-13

## Implemented

**Deployment**
- `deploy/systemd/` units: Django ASGI web (Daphne), Runtime Service, daily
  maintenance (outbox/log retention) with a systemd timer.
- `deploy/nginx/dnalinux.conf`: SPA/static serving, `/api`, `/admin`, `/health`
  proxy, WebSocket upgrade, upload-size cap, security headers, CSP,
  `server_tokens off`, TLS-ready comments.
- `deploy/install.sh`: idempotent package/venv/install/build/migrate/static/
  units/nginx flow, `.env` generation without overwriting, `--dry-run`,
  `--skip-packages`, `--skip-frontend`, `--no-start`, optional MCP registration.
- `deploy/backup.sh`: SQLite `.backup` + workspace tarball with 30-day pruning.
- `docs/known-limitations.md`: consolidated MVP limitations and deferred scope.

**Hardening and operations**
- Production headers: nosniff, same-origin referrer, DENY frames,
  same-origin opener policy, HSTS (including subdomains/preload under HTTPS),
  secure cookies, SSL redirect behind the proxy.
- Host-path redaction in runtime errors and log tails.
- Workspace deletion fallback via `podman unshare rm -rf` for subuid-owned tool
  outputs.
- Runtime Service periodically **adopts live containers** from a previous
  process: running containers are left alone, exited ones are validated and
  finalized, missing ones become `interrupted`; nothing is rerun.
- `manage.py prune_events` (outbox + log tails) and a daily maintenance timer.
- Dependency security: DRF upgraded to 3.18.3 clearing 2026 CVEs;
  `pip-audit` reports no known vulnerabilities; `npm audit --omit=dev` reports
  0.

**Remaining tools validated**
- **SPAdes 4.2.0** integrated; a synthetic 20 kb genome/60× paired-read run
  produced a 19,985 bp contig and scaffold (2 artifacts, validated).
- **Biopython 1.88** integrated; a FASTA statistics run produced validated JSON
  (2 sequences / 18 bases).
- All six initial tools are now **Available**: FastQC, fastp, SPAdes, BWA
  index/mem, samtools sort/index, Biopython.

**E2E**
- Playwright suite with a fake OpenAI-compatible Hermes server and a disposable
  SQLite/workspace root:
  - login → file explorer → upload
  - streaming chat through the real Django/Hermes client path
  - plan deep-link → approve → queued run visible in Runs
  - tool catalog shows the pinned FastQC version

## Verification

- **Backend: 99 pytest tests pass** (adds container adoption, deletion/cleanup,
  retention, and updated availability tests).
- **Frontend: 15 Vitest tests pass**; production build succeeds.
- **Playwright: 3 E2E tests pass** (`npm run e2e`).
- `manage.py check --deploy --tag security` is **clean** under HTTPS.
- `pip-audit -r backend/requirements.txt`: **no known vulnerabilities**.
- `npm audit --omit=dev`: **0 vulnerabilities**.
- `deploy/install.sh --dry-run` completes; unit/nginx templates are rendered.
- Real end-to-end runs on arm64: FastQC+fastp, BWA→samtools chain, SPAdes, and
  Biopython; digests verified; outputs validated; provenance recorded.

## Honest caveats

- The installer was validated with `--dry-run`/syntax checks, not executed
  end-to-end on a clean host. Review it before running.
- E2E uses a fake Hermes backend for determinism; real Hermes/Podman flows were
  verified manually (Phase 0/3/4 runs and the Phase 5 tool runs above).
- TLS certificates and HTTPS enablement are operator-supplied.
- See `docs/security-review.md` and `docs/known-limitations.md` for residual
  risks (workspace `0777` during execution, single-user MCP identity, no login
  rate limiting, tool-image trust, sequential execution, etc.).

**MVP status: Phases 0–5 complete.**
