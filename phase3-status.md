# Phase 3 — Execution (status)

**Date:** 2026-12-13

## Implemented

**Tool catalog**
- `tool-catalog/tools.yaml` with catalog revision `2026.12.13-1`, pinned image
  digests, parameter schemas, input slots (`required`, `required_when`,
  `cardinality`), named output groups, resource defaults, network policy, and
  smoke commands.
- Loader + `load_tool_catalog` management command; runs automatically after
  migrations. Models: `ToolDefinition`, `ToolVersion`.
- Pinned, verified versions:
  - FastQC 0.12.1 (`dnalinux/fastqc`)
  - fastp 1.3.3 (`dnalinux/fastp:1.3.3-conda`, binary at
    `/opt/miniconda3/bin/fastp`)
  - BWA 0.7.17 index + mem (`dnalinux/bwa:0.7.17-3-deb`)
  - samtools 1.20 sort + index (`dnalinux/samtools:1.20-3-deb`)
  - SPAdes 4.2.0 and Biopython 1.88 are catalogued as **Not yet integrated**
    and cannot be planned or run.

**Plan builder** (`apps/runs/plan_builder.py`)
- Server builds plans from the agent allowlist only: `goal`, step `id`,
  `tool_version_id`, `parameters`, `inputs`. `image`, `image_digest`,
  `outputs`, `display`, and unknowns are stripped and logged.
- Parameter validation against the catalog JSON Schema with defaults.
- File references by authoritative `file_id` (workspace ownership, `present`
  lifecycle, host existence, optional path-hint equality, size snapshot).
- Step-output references by `from_step`/`output`, restricted to earlier steps
  and declared output groups; cardinality is enforced after expansion.
- Output paths are adapter-computed inside `results/`; agents cannot supply
  them.
- Approve-time re-resolution rejects missing, renamed, or resized input files
  with re-propose guidance.
- Approval creates an `AnalysisRun` and one `RunStep` per plan step.

**Runtime Service** (`python manage.py run_runtime`)
- Claims queued steps atomically with SQLite-safe partial updates.
- Sequential step gating: a step cannot start until earlier steps completed.
- Chained-input re-check immediately before execution: producer completed,
  validation passed, and files still exist; no silent substitution.
- Image availability/pull, architecture check, and catalog digest verification
  before execution. A digest mismatch refuses to run.
- Rootless Podman with argv arrays, workspace-only mount at `/workspace`,
  `--userns=keep-id`, memory/CPU/wall-time limits, `--cap-drop ALL`,
  `no-new-privileges`, `/tmp` tmpfs, and network off unless the catalog opts in.
- Bounded log streaming (`RunStep.log_tail` + `EventRecord` chunks).
- Output validation adapters: FastQC HTML marker, fastp JSON + gzip magic, BWA
  SAM header/records, BAM BGZF magic + `samtools quickcheck` in a container,
  BAI magic.
- Execution failure and validation failure are distinct (`failure_stage`).
- Artifacts register as `WorkspaceFile` rows + `RunArtifact` rows with output
  groups, sizes, and formats.
- Provenance per run: tool version, image tag + digest, parameters, resolved
  inputs, exit codes, validation checks, timings, artifacts, catalog revision,
  Tonina revision, application version, runtime worker.
- Cancellation is best-effort: the endpoint sets `cancel_requested` and stops
  the active container; the service records `cancelled` honestly.
- Reconciliation on startup: live containers are left alone; exited containers
  are validated/finalized; missing containers become `interrupted`. Nothing is
  ever rerun automatically.

**Events and API**
- `EventRecord` outbox written by the Runtime Service in short transactions.
- `/ws/runs/{workspace_id}/` replays events after `last_seen_seq` and then
  polls; this is the cross-process bridge used in Phase 3 (a single dispatcher
  remains a Phase 5 optimization).
- REST: `/api/v1/tools/` (+ detail, smoke validate), `/api/v1/plans/`
  (+ detail/approve/reject), `/api/v1/runs/` (+ detail/logs/artifacts/cancel).

**Frontend**
- Tool catalog page with pinned digests, slots/groups, support status, and an
  explicit smoke-test action (requires a workspace).
- Plans page: list/detail, server-built steps with resolved inputs/outputs,
  approve/reject, stripped-field notice, and a Phase 3 JSON proposal panel for
  testing (assistant proposals arrive with the agent tool in Phase 4).
- Runs page: list/detail, per-step status, live logs over the runs socket,
  validation summary, artifact downloads, cancel, and collapsible provenance.

## Verification

- **Backend: 81 pytest tests pass**, including plan allowlist/stripping,
  unknown/missing slots, cardinality, duplicate IDs, forward references,
  parameter errors, hint mismatch, cross-workspace IDs, approve-time file
  changes, chained plan build, runtime success/execution failure/validation
  failure, chained gating, cancellation, reconciliation, plan/run API
  isolation, and runs WebSocket replay.
- **Frontend: 15 Vitest tests pass**; `tsc -b && vite build` succeeds.
- **Real Podman end-to-end (arm64):**
  - Scenario 1 (FastQC + fastp): completed, 8 artifacts; FastQC HTML and fastp
    JSON/clean FASTQs validated.
  - Scenario 3 (BWA index → BWA mem → samtools sort → samtools index):
    completed, 9 artifacts, 4 provenance steps; SAM validated, BAM passed
    `samtools quickcheck`, BAI present.
- Images resolved to the catalog digests; architecture verified.

## Known limitations / follow-ups

- SPAdes and Biopython are catalogued but **not integrated**; no run controls
  are shown for them.
- Plan-level approval only; per-step approval is intentionally out of scope.
  Editing parameters in the UI is not implemented yet; re-propose instead.
- A failed run is not automatically retried or resumed. Re-propose a new plan
  (inputs are re-resolved).
- The runtime does not adopt a container that is still running after a runtime
  restart; it leaves it alone and reports the state. A Phase 5 recovery
  improvement can attach to live containers.
- Workspace output directories and the workspace root are made `0777` while
  executing so root-image tools can write under `--userns=keep-id`. This is
  acceptable for the single-user host; the deployment uses a dedicated service
  user, and multi-user hardening is deferred.
- The runs outbox uses per-connection replay+poll instead of one dispatcher;
  correctness is preserved, but it is a Phase 5 scalability item.
- No Playwright E2E yet; real Podman smoke was run manually through the Runtime
  Service. `deploy/` units and `install.sh` are Phase 5.
- Frontend bundle is ~764 KB; code-splitting is a polish item.
