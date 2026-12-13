# Known limitations and deferred features

This is the MVP scope. Deferred items are deliberate; they are not stubbed or
simulated in the UI.

## Architecture and scale
- **Single user.** One admin-created user; no registration, roles, sharing, or
  multi-user isolation hardening. Every resource carries an owner for a future
  schema.
- **SQLite only, single ASGI process, single Runtime Service.** No Redis,
  Celery, PostgreSQL, or multiple web processes.
- **Runtime execution is sequential** (one step at a time; effective
  concurrency 1). The planned configurable concurrent-run cap (default 2) is not
  implemented; sequential execution is a stricter, simpler limit.
- **Runs outbox delivery uses per-connection replay + polling** over
  `/ws/runs/{workspace_id}/`. The planned single dispatcher is a scaling
  optimization, not yet implemented.
- **No workflow DAG engine.** Ordered plan steps only; no per-step approval.

## Agent and plans
- **MCP server is stdio and single-identity.** It runs as one configured
  DNALinux user; multi-user requires per-user gateways/profiles or an
  authenticated HTTP MCP transport.
- **Plan approval is UI-only.** `propose_analysis` never runs; `start_analysis`
  reports state only.
- **No parameter-edit UI.** Plans can be re-proposed with different parameters;
  the review dialog does not edit them.
- **Plan cards appear after a turn completes** (conversation-scoped refetch); no
  live `plan.proposed` streaming event during a turn.
- **Reviewed skill subset only:** `fastqc`, `fastp`, `spades`, `bwa-mem`,
  `samtools`, `biopython`. Other Tonina skills are disabled on the API-server
  platform; skill scripts are never executed. Skill guidance is not proof that a
  tool/image is installed or healthy.

## Tools and execution
- **Six tools integrated:** FastQC, fastp, SPAdes, BWA (index/mem), samtools
  (sort/index), Biopython. Other tools are not integrated and cannot be planned.
- **No automatic retry/resume.** Interrupted runs are reported honestly and may
  be re-proposed. A live container that outlives the runtime is adopted and
  finalized when it exits; it is never rerun.
- **Workspace deletion** requires Podman's `unshare` fallback for files written
  by root-image containers under `--userns=keep-id`.
- **No output checksums** (optional in the plan), no resumable uploads, no
  directory-structure upload, no upload cancellation.
- **SPAdes** is validated on a synthetic 20 kb genome; real datasets may need
  more memory/time than the default limits. The catalog exposes parameters;
  resource limits are workspace/run defaults.
- **Biopython** runs a small built-in statistics script, not arbitrary user
  Python.
- **No virus/content scanning** of uploaded files.

## Deployment and operations
- **Installer validated with `--dry-run` and shell syntax, not a clean-host
  end-to-end run.** Review `deploy/install.sh` before executing.
- **TLS is operator-supplied.** nginx ships an HTTP config with a commented TLS
  block; set `DNALINUX_HTTPS=true` after adding certificates.
- **Backups are manual** via `deploy/backup.sh`; no automated off-host backup or
  Litestream. The maintenance timer prunes outbox entries/log tails; it does not
  back up.
- **No login rate limiting/brute-force throttling.**
- **Workspace root/permissions** are relaxed to `0777` during execution for
  root-image tools; use a dedicated service user. Multi-user hardening deferred.
- **E2E uses a fake Hermes server** (Playwright); real Hermes/Podman flows were
  verified manually, not in CI.
- **No CI pipeline** in the repository.

## Frontend
- Frontend bundle is ~767 KB; code-splitting is a polish item.
- Mobile layout is functional but not a primary design target.
- No multi-select in the explorer and no resumable upload progress.
- Frontend primitives are hand-rolled Tailwind components; not the full
  Shadcn/UI set.

## Deferred by plan
S3/cloud storage, AWS Batch/detached execution, integrated terminal, messaging
platforms/notifications, file-format detection/biological previews/editing,
sample metadata registry/paired-read auto-detection, reference-data registry,
NCBI/SRA retrieval, hardware-detection page, automated DB backup, multi-user
roles/sharing, visualization integrations, Hermes cron/memory providers, and
per-workspace model switching.
