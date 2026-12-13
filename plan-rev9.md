# Project: DNALinux — AI-Powered Bioinformatics Workspace (MVP)

## Revision history

- **rev1** (2026-12-13) — resolves the review findings on `plan.md`:
  1. **File identity has an owning model.** `WorkspaceFile` (files app) defines `file_id`, lifecycle, rename/delete semantics, and reconciliation with host-side shell changes (§7, §13).
  2. **Catalog discovery is part of the tool surface.** `list_tools()` and `get_tool(tool_version_id)` are added; `list_files`, `get_artifacts`, and `propose_analysis` return contracts are specified (§9.2.1). The agent can now learn slot names, cardinalities, conditional requirements, and output-group names from the catalog instead of guessing.
  3. **Plan allowlist and examples corrected.** `goal` added to the allowlist; resolved examples are uniform; same-plan outputs are always referenced with `{"from_step": …}` while prior-run results are ordinary `WorkspaceFile` references (§8).
  4. **Cross-process WebSocket delivery specified.** The Runtime Service writes an append-only `EventRecord` outbox; a single dispatcher in the ASGI process broadcasts it. §12 no longer claims in-process dispatch for events produced by another process.
  5. **Ollama wording corrected.** The local daemon may serve a locally-pulled model or an Ollama-hosted cloud model; Diagnostics surfaces reachability/auth and model kind (§3, §4, §9.1, §16).
  6. **Conditional slot requirements defined** via `required_when` in the catalog contract and enforced in plan validation (§8, §10).
  7. Editorial: parameter keys are catalog-owned canonical names (not CLI flags); output groups declare cardinality; plan payloads use these names consistently.

- **rev2** (2026-12-13) — records Phase 0 verification against the pinned release (**Hermes Agent v1.0.3, 2026.9.24, commit `0d1146454c1f`**) with `glm-5.3-flash:cloud` through the local Ollama daemon; full evidence in `phase0-verification.md`. The **API server is confirmed** as the web-chat surface (streaming, session mapping, built-in and MCP tool calling, and `external_dirs` skills all verified); the fallbacks are not used. Adds the integration facts the plan must respect:
  1. **MCP tools are mediated by `tool_describe`/`tool_call`.** DNALinux tool cards unwrap the inner tool name/arguments; the catalog vocabulary is discovered through this wrapper (§9.2).
  2. **Hermes crash recovery uses `unknown` + `resolve-unknown`**; a graceful SIGTERM drains an in-flight tool and may complete the run honestly. Django's `ChatService` must surface and resolve `unknown`, never treat it as success (§9.4).
  3. **API-server authentication** uses a bearer `API_SERVER_KEY` held as a host secret; Django reads it from the environment, never the DB or browser (§9.1, §15).
  4. **Skill identity comes from `SKILL.md` frontmatter** (`bwa-mem`, `seurat-load-qc`), not directory names; `external_dirs` points at `skills/hermes` (§9.3).
  5. **Diagnostics must not rely on Ollama `/v1/models`** to prove a cloud-backed model exists (it listed only locally pulled models); use the Hermes-configured model plus a direct probe (§16).

- **rev3** (2026-12-13) — records Phase 2 (web chat) implementation and the constraints it established:
  1. **Hermes built-in toolsets are disabled on the api_server platform.** Phase 2 runs with `platform_toolsets.api_server: [no_mcp]`; Hermes otherwise exposes terminal/file/web/browser tools that bypass Django authorization. Phase 4 must configure an explicit MCP-only list for the DNALinux server and never re-enable built-ins (§9.2).
  2. **WebSocket origin validation uses configured SPA origins.** The Channels validator accepts `CSRF_TRUSTED_ORIGINS` plus `ALLOWED_HOSTS`-derived origins; the Vite dev origin carries a port. Channels' validator rejects a handshake with no `Origin` header (§12).
  3. **Provider/model status comes from `/api/model/options`.** `/v1/models` is only the stable `hermes-agent` alias; Ollama model kind and tool capability come from `/api/tags` + `/api/show` (§9.1, §16).
  4. **Phase 2 is implemented:** conversations, messages, AgentRun, ChatService, WebSocket streaming, stop/regenerate, REST fallback, read-only inference status, and the chat UI (`phase2-status.md`).

- **rev4** (2026-12-13) — records Phase 3 (execution) implementation and corrections:
  1. **BWA mem emits SAM, not a sorted BAM.** The chained example and catalog use `alignment_sam`; a samtools sort step consumes it (§8, §10). The earlier example's `sorted_bam` was wrong.
  2. **Execution output directories and mount permissions.** Under rootless Podman with `--userns=keep-id`, root-image tools (FastQC/BWA/samtools) write as a subuid. The runtime creates output parents and makes the workspace root writable for the run. Deploy with a dedicated service user; multi-user hardening remains deferred (§10, §11, §15).
  3. **Phase 3 pins:** FastQC 0.12.1, fastp 1.3.3 (binary at `/opt/miniconda3/bin/fastp`), BWA 0.7.17, samtools 1.20. SPAdes and Biopython are catalogued as **Not yet integrated**.
  4. **Runs outbox delivery** uses per-connection replay plus polling in Phase 3; a single dispatcher remains a Phase 5 optimization (§12).
  5. **Phase 3 is implemented:** catalog + loader, plan builder, Podman client, Runtime Service, validation/artifacts/provenance, tools/plans/runs UI (`phase3-status.md`). Plan proposals are created through REST in Phase 3; `propose_analysis` via the DNALinux MCP server is Phase 4.

- **rev5** (2026-12-13) — records Phase 4 (agent tools) implementation and corrections:
  1. **MCP transport is stdio, not ASGI.** Hermes launches `manage.py run_mcp_server` as a host-side child; tools authorize every workspace, plan, and run against one configured DNALinux user. This is the Phase 0-verified MCP path; an ASGI HTTP transport is not used. The MCP server has no container/Podman access (§4, §9.2).
  2. **Toolset and skill policy:** `platform_toolsets.api_server: [dnalinux]` exposes the MCP server only (built-in Hermes toolsets stay disabled), and `skills.platform_disabled.api_server` disables the 33 unreviewed native skills. `get_skill` enforces the same six-skill subset (§9.2, §9.3).
  3. **Plans link to conversations.** `propose_analysis` accepts `conversation_id`; the chat shows conversation-scoped plan cards and deep-links to review. Approval remains UI-only; `start_analysis` is report-only (§8, §9.2, §12).
  4. **Phase 4 is implemented** (`phase4-status.md`).

- **rev6** (2026-12-13) — records Phase 5 production readiness:
  1. **Deployment packaged:** systemd units for web/runtime/daily maintenance, an nginx SPA+proxy+WebSocket config with CSP/security headers, an idempotent `install.sh`, and `backup.sh` (`deploy/`).
  2. **All six initial tools are available.** SPAdes 4.2.0 and Biopython 1.88 were integrated and validated with real runs; the earlier “not yet integrated” statuses are removed (§10).
  3. **Runtime hardening:** live-container adoption after a restart, host-path redaction in errors/logs, `podman unshare` deletion fallback for subuid-owned outputs, and outbox/log-tail pruning with a systemd timer (§11, §12, §17).
  4. **Sequential execution is the effective concurrency cap (1).** The planned configurable cap of 2 is deferred; running one step at a time is a stricter, honest limit (§17).
  5. **E2E, security review, and limitations are documented.** Playwright covers the core UI with a fake Hermes; real Hermes/Podman flows were verified manually. `docs/security-review.md`, `docs/known-limitations.md`, and `phase5-status.md` record the results (`phase5-status.md`).

- **rev7** (2026-12-13) — **all Tonina skills are available by default.** `DNALINUX_ENABLED_SKILLS` defaults to `*` (every skill in `skills/hermes`), and the Hermes `skills.platform_disabled.api_server` blacklist was removed. A comma-separated `DNALINUX_ENABLED_SKILLS` list can still restrict the chat prompt and `get_skill`; mirror any restriction in Hermes. This supersedes the Phase 4 reviewed-subset policy (§9.3).

- **rev8** (2026-12-13) — **adds `list_skills()` to the MCP tool surface.** `list_tools` is the executable tool catalog, not a skill list; without an enumeration tool the agent inferred a skill count from the six tools plus any skill it fetched by name. `list_skills` returns the authoritative enabled-skill list and count, and the system prompt forbids inferring skill counts from `list_tools` (§9.2, §9.3).

- **rev9** (2026-12-13) — **conversation selection moved to a top-header dropdown.** The dedicated conversation column between Project Data and chat is removed; a dropdown in the top bar keeps new/search/rename/delete and remembers the selected conversation per workspace. This restores horizontal space to the chat and explorer (§5, §8).

## 1. Project Overview

Build a production-quality Django web application for **DNALinux**, an AI-powered bioinformatics workspace. In this MVP, researchers can:

- Manage local research workspaces and datasets through a file explorer
- Chat with an AI assistant (via a pinned Hermes Agent) that proposes reviewable analysis plans
- Run real, containerized bioinformatics tools (rootless Podman) after per-plan approval
- Monitor runs, inspect logs, and download validated outputs
- Chain a few tools into an ordered plan (the plan *is* the workflow)

Examples of intended requests:

- Assess FASTQ quality with FastQC, then trim with fastp.
- Assemble a bacterial genome with SPAdes.
- Align reads to a reference with BWA, sort and index with samtools.
- Calculate sequence statistics with Biopython.

This is not a chatbot. It is a workspace where conversations, datasets, approved tool runs, and results share the same project context. It must execute real tools and parse real outputs — it must never fabricate QC metrics, alignments, assemblies, or summaries.

**Core principles (priority order):**

1. Correct execution of real tools
2. Scientific honesty: exit code zero alone is never success; AI interpretation is labeled as interpretation
3. Workspace isolation and path safety
4. Simple, maintainable architecture
5. Researcher UX

**Execution ownership (single rule):** every tool run has exactly one lifetime owner — the DNALinux Runtime Service. Hermes owns conversations, skills, and the chat interface. It never touches containers, the Podman socket, or run state except through the authorized DNALinux agent tools (§9.2). The original plan's multi-owner reconciliation matrix, Hermes-owned background processes, and container terminal backend are out of scope (§2).

**Integrity rule (from the original plan, unchanged):** the assistant may interpret results, but never presents a result absent from actual tool output. The tool catalog and parameter schemas, not the agent, decide what can run.

## 2. Explicitly Deferred

Cut from this plan; roadmap for later versions. Do not implement; do not stub dishonestly.

- **S3 / cloud storage** — files managed on the host; users upload directly
- **AWS Batch / detached execution** — local rootless Podman only
- **Integrated terminal** — users have shell access on the host VM
- **Messaging platforms (Telegram, Discord, Slack, …)** — enabled later by adding platform adapters to the already-running Hermes gateway; no application change required beyond pairing and permissions work. Same for run-completion notifications to messaging, and per-platform approvals
- **File-format detection, biological previews, and editing** — the explorer is format-agnostic with a bounded plain-text preview only (§7)
- **Sample metadata registry, paired-read auto-detection** — users attach and label files explicitly
- **Reference-data registry / admin downloads** — references are ordinary workspace files
- **Separate workflow engine (DAGs, per-step approval)** — ordered plan steps suffice
- **NCBI/SRA retrieval**
- **Hardware-detection page** — small status endpoint instead
- **Litestream / automated DB backup** — documented manual backup
- **Multi-user isolation hardening, registration, roles, sharing**
- **Visualization integrations (JBrowse etc.)**
- **Other Hermes capabilities**: cron jobs, agent-authored/scheduled tasks, memory providers
- **Per-workspace model switching** — v1 uses the Hermes-configured default model

## 3. Technology Stack

**Backend**

- Python 3.12+, Django 5.2 LTS, Django REST Framework, Django Channels + ASGI (Daphne/Uvicorn)
- SQLite in WAL mode as the sole database. No Redis, Celery, or PostgreSQL. Single ASGI process, IMMEDIATE transactions, configured busy timeout, short transactions that never span a Podman or Hermes call
- **Hermes Agent** — pinned to **v1.0.3 (2026.9.24, commit `0d1146454c1f`)** from the official `NousResearch/hermes-agent` repo, git install on Python 3.14.9; Phase 0 verified (§9.5, `phase0-verification.md`)
- **Ollama daemon** at `127.0.0.1:11434` as the LLM provider for Hermes. The daemon may serve a locally-pulled model or an Ollama-hosted cloud model; no separate provider API key is required. Cloud-backed models require an Ollama account/sign-in on the host and outbound network access. Diagnostics reports reachability, auth, and model kind honestly (§16)
- `podman` (or its REST socket) for container execution
- **DNALinux MCP server** exposing the agent tool set (§9.2) — the single integration surface for the Hermes chat path
- Pydantic for plan/parameter validation

**Frontend**

- React, TypeScript, Vite, Tailwind CSS, Shadcn/UI, Lucide Icons, TanStack Query, Zustand, React Markdown with syntax highlighting, resizable panel library

The browser never connects to the Podman socket. Django is authoritative for auth, workspaces, files, tool catalog, plans, runs, and chat persistence.

## 4. Deployment Topology

Single configuration, host-native:

```
Browser (React) ── Django + Channels (systemd, Nginx) ── SQLite (WAL)
                       │            │
        Runtime Service (systemd)  Hermes Gateway (systemd)
              │                        ├── API server (OpenAI-compatible, localhost) ← web chat path
              │                        └── skills: pinned Tonina (external_dirs)
              └── rootless Podman (dedicated service user, linger) → dnalinux/* tool images
                            Ollama daemon (localhost:11434)
```

- Django + Channels + Nginx behind systemd; single ASGI process
- **Runtime Service**: supervised process (Django management command) that claims and supervises AnalysisRuns by polling SQLite; never holds DB transactions across Podman calls. It reports state and events only by writing the DB outbox (§12)
- **Hermes Gateway**: `hermes gateway` as a systemd service. Enabled surface: the **API server** (OpenAI-compatible HTTP, bound to localhost) — the web-chat path. Skills load from the pinned Tonina revision via `skills.external_dirs`. Messaging platform adapters are simply not enabled in the MVP and can be added later (§2)
- **MCP server**: a stdio Django management command (`manage.py run_mcp_server`) launched by Hermes as a host-side child process, scoped to one DNALinux user and authorizing every workspace/plan/run against that user (Phase 4). It has no Podman/container access. Plans it proposes are linked to the conversation and surfaced by the web UI; if a live streaming plan event is required later, use the outbox (§12)
- Tool images pulled from the `dnalinux` Docker Hub namespace via the OCI registry protocol; tags resolved to immutable digests
- Host storage: `~/DNALinuxWorkspaces/<workspace-uuid>/{data,references,results,scripts,runs}`; bind-mounted into containers at `/workspace` with `--userns=keep-id`
- Ollama daemon at `http://127.0.0.1:11434`; Hermes is configured to use it as its provider. The model behind it may be locally pulled or Ollama-hosted cloud (Ollama sign-in + outbound network); Diagnostics distinguishes these honestly (§16)
- SQLite on local instance storage only; manual backup documented

No privileged container-engine socket. The Podman socket and the MCP server are reachable only by host-side components, never by the browser or containers.

## 5. Application Layout and Design

Four primary areas: top navigation (workspace selector, settings), left file explorer (resizable/collapsible), main assistant + results area, bottom run-status/log panel. Drawers for Tool Catalog, Runs, Settings.

```
┌────────────────────────────────────────────────────────────────┐
│ DNALinux   Workspace ▼     Tools   Runs     Model ▼   ⚙       │
├──────────────┬─────────────────────────────────────────────────┤
│ PROJECT DATA │ Conversation ▼                                  │
│              │  User: Check these reads and trim adapters.     │
│ data/        │  DNALinux: Proposed analysis                    │
│ references/  │   1. FastQC on sample_R1/R2.fastq.gz            │
│ results/     │   2. fastp (adapters, Q20 trimming)             │
│ scripts/     │   [Review parameters] [Approve and run]         │
│ runs/        │  Tool card: ✓ fastp 0.23 · dnalinux/fastp@digest│
│              ├─────────────────────────────────────────────────┤
│ [Upload ▲]   │ Run logs (step 2/2) · Validating outputs…       │
└──────────────┴─────────────────────────────────────────────────┘
```

Design: dark mode default (palette per original plan), light mode support; Inter or similar; JetBrains Mono for paths, commands, digests, logs; accessible contrast; loading/empty/error states; toasts; tooltips; keyboard navigation.

Run states (condensed):

| State | Meaning |
| --- | --- |
| Draft / Awaiting approval | Plan proposed; not runnable until approved |
| Pulling image | Image acquisition |
| Running | Tool executing; step x/y for multi-step plans |
| Validating outputs | Post-run checks |
| Completed / Completed with warnings | Validation passed / valid with warnings |
| Failed / Cancelled / Unknown | Execution or validation failed / cancelled / interrupted awaiting reconciliation |

Failed execution and failed validation are shown distinctly. A green indicator is never shown merely because a container exited zero.

## 6. Authentication and Workspaces

- Django auth: login/logout, sessions, password change. One admin-created user initially; every resource carries `owner` so multi-user is a schema matter later
- **Workspaces**: name, owner, UUID host directory, timestamps. Create, rename, delete, switch, set default. Workspace settings: enabled tools, per-run memory/CPU/wall-time limits, optional agent instructions (plain text **stored in Django** — never read from files inside the workspace mount, which is user-writable and untrusted)

## 7. File Explorer and Storage

Local storage only; one `StorageProvider` interface so future backends plug in — no S3 now.

**Explorer**: collapsible/resizable tree (~280 px default), lazy loading, multi-select, search, sorting (folders first), drag-and-drop upload, refresh after runs, keyboard navigation. Toolbar: upload, new folder, delete, download, search, add-to-chat.

**Context menu (only valid actions)**: Download, Rename, Delete (confirm; directories state all contents are affected), Copy path, Copy canonical workspace path, Add to chat, Preview.

**Uploads**: single/multi-file with progress and cancellation, streamed (never fully buffered in memory), configurable size limit, duplicate names get an auto " (1)" suffix. No directory-structure upload, no resumable/multipart transfers.

**Preview**: bounded plain-text preview (first N KB) for obvious text files (.txt, .md, .csv, .tsv, .json, .py, similar). **No format detection, no biological previews, no editing, no save.** Binary files show size only. HTML tool reports open via download or a `sandbox`ed iframe with no same-origin scripts.

**Canonical paths** (shown in UI; usable by tools):

```
/workspace/data/sample_R1.fastq.gz
/workspace/results/fastp/report.html
```

Host paths are never exposed. All path resolution is server-side and symlink-safe; every container/agent operation references workspace-relative paths validated against the workspace root.

### 7.1 File identity — `WorkspaceFile`

Every file the system can plan against has a stable database identity. Paths are not identities; `file_id` is.

- **Model** (`files` app): UUID primary key, workspace FK, normalized workspace-relative path (unique per workspace), size in bytes at last registration, optional checksum (nullable this iteration), lifecycle state `present | missing`, created/updated timestamps.
- **Creation**: a row is created on upload, on run-artifact registration, and lazily when the explorer or `list_files` discovers a file that has no row yet (files may be placed by the user's host shell, §2). `file_id` values are never reused.
- **Rename through Django** updates the path and preserves `file_id`. Delete through Django removes the row and the file. Both are workspace-authorized.
- **External changes** (host shell): reconciliation during listing and plan re-resolution detects them. A vanished file marks its row `missing`; a new path gets a new `file_id`. An existing `file_id` never silently rebinds to a different path, so a draft plan referencing a renamed/moved file fails honestly instead of consuming the wrong data.
- **Authorization**: resolving a `file_id` always checks workspace ownership; an ID from another workspace is rejected.
- **Agent visibility**: the agent learns `file_id` only through `list_files`/`get_artifacts` (§9.2.1). It may supply a path hint, which is display-only and must match server-side resolution (§8).

## 8. Assistant Chat and Analysis Plans

**Chat**: conversation selector dropdown in the top header (new, rename, delete, search; the selection is remembered per workspace), persisted messages (Django is authoritative; Hermes session IDs are references), streaming tokens, stop generation, regenerate, copy, Markdown with highlighting, links to runs/artifacts. Model selector shows Hermes's configured provider/model (read-only status in v1; §9.1). Keyboard: Enter send, Shift+Enter newline, Esc stop. Messages may carry ordered references to added `WorkspaceFile`s ("add to chat"); only names, sizes, and labels are sent to the model.

**Analysis plans.** For execution-oriented requests, the assistant proposes a **reviewable plan**. Django builds the authoritative, server-validated plan **from an allowlist of agent-proposed fields** (§9.2); the agent never supplies server-resolved data.

**Field ownership:**

| Field | Owner |
| --- | --- |
| `goal`, `steps[].id`, `tool_version_id`, `parameters`, `inputs` (slots → references) | **Agent-proposed** |
| `display`, `image`, `image_digest` | **Server-resolved** from the catalog via `tool_version_id` — never agent-supplied |
| Slot names (`reads_1`, `reads_2`, `reference`, …), slot `required`/`required_when`/`cardinality` | **Catalog-defined** (§10); the agent can only *fill* declared slots |
| `outputs` (named output groups, their cardinality, and result paths) | **Server/adapter-computed** from the tool adapter contract + parameters |
| Input `file_id` | **Authoritative identifier** of a `WorkspaceFile` (§7); `path` is an agent-supplied hint that must match re-resolution at approval |

**The two reference forms (the only valid input values):**

```json
{ "file_id": "uuid", "path": "workspace-relative/path" }        // file reference
{ "from_step": "s_idx", "output": "bwa_index" }                 // step-output reference
```

**Expansion and cardinality.** Each reference expands to result paths: a file reference expands to exactly one path; a `from_step/output` reference expands to the validated path list of that named output group. A slot holds one reference or a list of references; after expansion, the total path count must satisfy the slot's declared `cardinality` (`one` = exactly one path; `many` = one or more). Output groups declare the same `one | many` cardinality.

**Same-plan vs prior-run inputs.** A file reference must point at a `WorkspaceFile`, including files produced by *earlier completed runs* (they are ordinary workspace files once registered). Outputs produced by a step **within the same plan** are referenced only via `from_step`, never by path — this is what makes per-step validation gates meaningful.

**Example — the validated, server-built plan (post-validation state):**

```json
{
  "plan_id": "uuid",
  "goal": "Trim adapters and low-quality bases from paired-end reads",
  "steps": [
    {
      "id": "s1",
      "tool_version_id": "uuid-fastqc-0.12.1",
      "display": "FastQC 0.12.1",
      "image": "dnalinux/fastqc",
      "image_digest": "sha256:…",
      "parameters": {},
      "inputs": {
        "reads": [
          { "file_id": "uuid-R1", "path": "data/sample_R1.fastq.gz", "size_bytes": 152840000 },
          { "file_id": "uuid-R2", "path": "data/sample_R2.fastq.gz", "size_bytes": 151101000 }
        ]
      },
      "outputs": {
        "qc_reports": ["results/fastqc/sample_R1_fastqc.html", "results/fastqc/sample_R2_fastqc.html"]
      }
    },
    {
      "id": "s2",
      "tool_version_id": "uuid-fastp-0.23.4",
      "display": "fastp 0.23.4",
      "image": "dnalinux/fastp",
      "image_digest": "sha256:…",
      "parameters": { "qualified_quality_phred": 20 },
      "inputs": {
        "reads_1": { "file_id": "uuid-R1", "path": "data/sample_R1.fastq.gz", "size_bytes": 152840000 },
        "reads_2": { "file_id": "uuid-R2", "path": "data/sample_R2.fastq.gz", "size_bytes": 151101000 }
      },
      "outputs": {
        "read_1_out": ["results/fastp/sample_R1.clean.fq.gz"],
        "read_2_out": ["results/fastp/sample_R2.clean.fq.gz"],
        "report":     ["results/fastp/fastp.json"]
      }
    }
  ]
}
```

**Example — chained steps (fragment of an alignment plan, Scenario 3):** the trimmed reads and the BWA index are outputs of earlier steps in the same plan, so they use `from_step`; the reference is an ordinary workspace file.

```json
{
  "id": "s_align",
  "tool_version_id": "uuid-bwa-mem-0.7.17",
  "display": "BWA 0.7.17 (mem)",
  "image": "dnalinux/bwa",
  "image_digest": "sha256:…",
  "parameters": { "threads": 2 },
  "inputs": {
    "reads_1":   { "from_step": "s_trim", "output": "read_1_out" },
    "reads_2":   { "from_step": "s_trim", "output": "read_2_out" },
    "reference": { "file_id": "uuid-ref", "path": "references/ref.fasta", "size_bytes": 3110000 },
    "bwa_index": [ { "from_step": "s_idx", "output": "bwa_index" } ]
  },
  "outputs": { "alignment_sam": ["results/align/sample.sam"] }
}
```

A following `samtools sort` step consumes `{"from_step": "s_align", "output": "alignment_sam"}` and produces `sorted_bam`; `samtools index` then consumes that `sorted_bam`. BWA itself writes SAM, not a sorted BAM.

**Plan-validation flow** (the authoritative rules):

1. **Build from allowlist**: the server constructs the plan from `goal`, `tool_version_id`, `parameters`, `inputs`, and `steps[].id` only. Server-owned fields emitted by the agent (`image`, `image_digest`, `outputs`, invented slots) are **stripped and logged** — never trusted, never displayed. Validation errors are returned to the agent by `propose_analysis(…)` so it can correct the proposal.
2. **Resolve**: `tool_version_id` → catalog version (display, image, tag→digest); each `file_id` → `WorkspaceFile` (resolved path, size, workspace ownership); each `from_step/output` → a named output group of an **earlier** step. Enforce slot names, `required`/`required_when` (evaluated against the validated parameters), cardinality after reference expansion, and output-group cardinality. Unknown slots, missing required slots, extra slots, unresolved IDs, duplicate step IDs, forward/self/cyclic `from_step`, or a hint path that doesn't match resolution → **rejected with a specific error**.
3. **Approve-time re-resolution**: every `file_id` is re-resolved against the current workspace at approval; a file that is missing, renamed, or whose actual size differs from the proposal-time snapshot invalidates the plan ("re-propose with current files") — no silent substitution. Chained references are re-checked just before that step starts: the producing step must have completed and passed validation, and the group must still expand to the declared cardinality.
4. **Provenance** records every resolved input (file_id, resolved path, size) and every chained output source.

Other rules (unchanged): parameters are validated against the tool's canonical parameter schema and mapped to argv by the catalog-owned adapter (the agent never supplies flags); the agent cannot execute anything — runs start **only** through the authorized Django `approve` endpoint after explicit user approval; single permission mode: **ask before running**; plans render as structured cards with an edit-parameters dialog, Approve/Reject; large data is never injected into model context — only names, sizes, and user labels are sent.

**Status indicators** derive from real state: proposing plan, awaiting approval, pulling image, running `<tool>` (step x/y), validating outputs, completed/failed. Hermes reasoning/chain-of-thought is never exposed; AI summaries are labeled as interpretation.

## 9. Hermes Integration

## 9.1 Pinned Release and Integration Surfaces

Pin one `hermes-agent` release from the official repository and record its version/commit. Review official docs before implementation; do not invent Hermes APIs or treat third-party articles as authoritative.

Web chat is the only chat surface in the MVP, with a decision rule:

| Surface | Use | Notes |
| --- | --- | --- |
| `hermes gateway` **API server** (OpenAI-compatible HTTP, localhost) | **Web chat path (default)** | One gateway process serves chat + skills |
| **Python library** (`AIAgent` embedding) | Fallback web path if the API server cannot meet streaming + tool-calling + session-mapping needs | Verified in Phase 0 |
| Built-in minimal Ollama tool-calling loop | **Last-resort exit ramp** to the same Django tool contract | Does not affect tool investment (§10, §11) |

**Decision rule (Phase 0):** prefer the API server; if it cannot support streaming with tools and stable session mapping, switch web chat to the Python library. Define the Django-side `ChatService` interface so any of the three options can slot in.

**Phase 0 result (2026-12-13): API server selected.** Against Hermes Agent v1.0.3 the API server passed the §9.5 checks — streaming, `X-Hermes-Session-Id` session mapping and restoration, built-in and MCP tool calling, and `external_dirs` skills — so the Python-library fallback and the Ollama loop exit ramp are not used. Evidence and the exact commands are in `phase0-verification.md`.

**Phase 2 status (2026-12-13): web chat implemented.** Conversations, messages, AgentRun, `ChatService`, WebSocket streaming, stop/regenerate, a REST fallback, and inference status are in place; see `phase2-status.md`. Provider/model status is read from `/api/model/options` (top-level `provider` and `model`); `/v1/models` is only the stable `hermes-agent` alias. Ollama model kind and tool capability are derived from `/api/tags` and `/api/show`.

**API-server authentication.** Django authenticates every request with `Authorization: Bearer <API_SERVER_KEY>`. The key is a host secret read from Django's environment (or a root-owned env file), never stored in the DB, returned to the browser, written to logs, or mounted into containers (§15).

**Model configuration (v1)**: Hermes is configured once (by install docs) to use the local Ollama daemon. The model may be locally pulled or an Ollama-hosted cloud model; the DNALinux UI displays the configured provider/model read-only, and Diagnostics reports reachability/auth and model kind (§16). Per-workspace model selection is deferred (§2).

## 9.2 DNALinux Agent Tools (the Single Tool Surface)

Expose exactly these DNALinux tools to Hermes via the **DNALinux MCP server** (configured in Hermes through its documented MCP mechanism), authorized server-side to the active user's workspace:

```
list_files(path?)
list_tools()
get_tool(tool_version_id)
read_text_file(path, max_bytes)      # bounded, text files only
propose_analysis(plan_json)          # built from the allowlist, validated, surfaced for approval
start_analysis(plan_id)              # never bypasses approval; see contract below
get_run_status(run_id)
get_run_logs(run_id, tail)
get_artifacts(run_id)
list_skills()                        # authoritative enabled-skill list and count (§9.3)
get_skill(name)                      # optional fallback; native loading is primary (§9.3)
```

The agent must not: invoke Podman or a shell, construct container arguments, reach outside the authorized workspace, receive credentials, or bypass approval. Permissions are enforced in Django services, not in prompts or Hermes configuration.

**Hermes MCP mediation (Phase 0 verified).** Hermes exposes an MCP server's tools through two built-in tools: `tool_describe` (inspect a tool's schema) and `tool_call` (invoke it). A `propose_analysis` invocation therefore reaches the model as `tool_call` carrying the DNALinux tool name and arguments. Django renders the activity card from the **inner** call (tool name, sanitized arguments), not from the wrapper name; server-side authorization and the §8 allowlist are unchanged. Phase 0 proved the plumbing with a temporary stdio smoke server; Phase 4 re-verifies it with the real DNALinux MCP server.

**Hermes built-in toolsets are disabled on the api_server platform (Phase 2).** Hermes otherwise exposes `terminal`, `file`, `web`, `browser`, and similar tools that bypass Django authorization. The deployment sets `platform_toolsets.api_server` to an explicit MCP-only selection: `[no_mcp]` while no DNALinux MCP server exists (Phase 2), then the DNALinux MCP server name (and no built-in toolsets) in Phase 4. Built-in toolsets must never be re-enabled for the api_server platform. Phase 2 verified the resulting surface is empty (`/v1/toolsets` reports no enabled toolsets).

**Phase 4 MCP implementation.** `manage.py run_mcp_server` speaks MCP stdio and runs as one configured user; every tool authorizes workspace/plan/run ownership per call. `propose_analysis` validates the proposal, attaches it to the conversation, and returns specific errors without running anything; `start_analysis` only reports approval/run state. The server exposes exactly the tools above and has no container or Podman access.

### 9.2.1 Tool contracts

All paths are workspace-relative and all results are workspace-scoped. No tool returns host paths, secrets, raw dataset contents beyond the bounded text read, or container arguments.

```
list_files(path?) -> [
  { file_id, path, kind: "file"|"dir", size_bytes }   # file_id present for files; listing reconciles §7.1
]

list_tools() -> [ enabled tool versions only
  { tool_version_id, display, category, support_status,
    slots: [ { name, required, required_when, cardinality, description } ],
    output_groups: [ { name, cardinality } ] }
]

get_tool(tool_version_id) -> {
  tool_version_id, display, category, support_status,
  parameters_schema,                 # JSON Schema, canonical parameter names
  slots: [ { name, required, required_when, cardinality, description } ],
  output_groups: [ { name, cardinality, validation_summary } ]
}

read_text_file(path, max_bytes) -> { path, content, truncated, size_bytes }

propose_analysis(plan_json) -> {
  plan_id?, status: "proposed"|"rejected",
  errors: [ { step_id?, slot?, code, message } ],
  stripped_fields: [ … ]             # server-owned fields the agent tried to set
}

start_analysis(plan_id) -> {
  approval: "awaiting"|"approved"|"rejected",
  run: null | { run_id, status }     # starts nothing; reports state. A run exists only if the user
}                                    # already approved through the Django endpoint (§8).

get_run_status(run_id) -> {
  run_id, status,
  steps: [ { id, status, validation, started_at, completed_at } ]
}

get_run_logs(run_id, tail) -> { run_id, truncation, lines: [ … ] }

get_artifacts(run_id) -> [
  { file_id, path, size_bytes, output_group, validation }
]

list_skills() -> {
  count,
  skills: [ { name, description, category } ]   # enabled skills only
}

get_skill(name) -> skill guidance text (bounded), or a not-enabled error
```

`list_tools`/`get_tool` are the **authoritative vocabulary source for executable tools**: slot names, `required_when` conditions, cardinalities, parameter schema, and output-group names all come from the catalog. `list_skills` is the authoritative skill enumeration; `list_tools` is not a skill list, and the agent must not infer skill counts from it. A system-prompt summary may repeat this vocabulary for convenience, but it is never the source of truth and never overrides the catalog.

Agent tool activity is rendered as cards (tool name, purpose, status, sanitized parameters — e.g., the `propose_analysis` card becomes the interactive plan review).

## 9.3 Skills and Tonina

- Pin the Tonina revision (a tagged repo checkout); register it with Hermes via `skills.external_dirs` so SKILL.md files load natively (progressive disclosure, slash commands) — the plan needs **no** custom loader. The configured directory is the checkout's `skills/hermes`; Phase 0 saw all 77 skills load from it
- **Skill identity is the `SKILL.md` `name:` field** (e.g. `bwa-mem`, `seurat-load-qc`), not the directory name (`bwamem`, `seurat_load_qc`). `/v1/skills`, `skills_list`, and slash commands use the frontmatter name; the enabled subset is recorded by that name
- **Skill availability (rev7):** all skills in `skills/hermes` are available by default. `DNALINUX_ENABLED_SKILLS=*` enables every skill for the chat prompt and `get_skill`, and there is no Hermes platform blacklist. A comma-separated `DNALINUX_ENABLED_SKILLS` list can restrict the prompt/`get_skill`; mirror that restriction in `skills.platform_disabled.api_server`. Native skill loading remains primary; skill scripts are never executed
- Record, in every `AgentRun`, which Hermes session ran and the Tonina revision visible to it
- Standing rules from the original plan, verbatim in spirit:
  - A skill is **guidance, never an authorization policy**; it does not prove an image is installed or healthy
  - Skill scripts are **never executed**; skill guidance is translated into reviewed `tool-catalog` definitions only
  - All Tonina skills are available by default; if the deployment restricts them, record the enabled subset and mirror it in Hermes
- Per-workspace instructions (from Django) are injected in the system context alongside Hermes's configured SOUL.md — which DNALinux provisions minimally (agent identity + scientific-restraint rules: interpretation is not proof; never claim results absent from outputs)

## 9.4 Session Persistence — Honest Boundaries

- Django persists all messages; Hermes session IDs are **references**, and `AgentRun` records the mapping
- Session persistence does not prove process survival: after a gateway restart, sessions resume as sessions (documented Hermes behavior) while any *tool runs* — which the Runtime Service owns and recovers independently — are reconciled from actual runtime state (§11). Never treat a restored Hermes session as evidence that a container kept running
- **Observed Hermes run recovery (Phase 0).** Graceful SIGTERM drains an in-flight tool call; if it finishes within the drain budget the turn completes honestly. Hard-killing the gateway leaves the run `unknown` (with `admission_id` and `execution_generation`), which is non-terminal: the session refuses later turns until `POST /v1/runs/{run_id}/resolve-unknown` acknowledges it, settling as `interrupted`. Django's `ChatService` must surface this state and resolve it explicitly. An `unknown` Hermes turn is never displayed as a successful answer, and it never implies that a DNALinux tool run survived

## 9.5 Phase 0 Verification Checklist (against the pinned release)

**Status: verified 2026-12-13 against v1.0.3 (commit `0d1146454c1f`) — see `phase0-verification.md`.** The API server was selected; all items below passed with `glm-5.3-flash:cloud` through the local Ollama daemon. MCP was verified with a temporary stdio smoke server (the DNALinux MCP server does not exist yet) and must be re-run in Phase 4 against the real tool schemas.

Verify — with real integration tests, not documentation inference:

- Session creation/restoration and streaming on the **API server** and, if needed, the **Python library**
- Tool-calling through the DNALinux MCP server (list files, **catalog discovery via `list_tools`/`get_tool`**, propose/start/status), with returned schemas matching what Django validation enforces
- Skills from `external_dirs` (pinned Tonina) appear and load; slash commands work
- Gateway restart behavior: sessions reconnect; open tool calls are marked and resumed or failed honestly; no duplicate execution results
- Ollama-as-provider works end-to-end, including tool calling with the selected model (local or Ollama-hosted), and Diagnostics correctly reports reachability/auth/model kind
- Documented fallback if any check fails (§9.1 decision rule / exit ramp)

## 10. Tool Catalog and Execution

Images come from the `dnalinux` Docker Hub namespace via the OCI registry protocol.

**Catalog**: a versioned JSON/YAML fixture in the repository (with a catalog revision string), loaded into the DB at startup/migration. Initial tools — small, reliable set:

| Tool | Image | Use |
| --- | --- | --- |
| FastQC | dnalinux/fastqc | QC reports |
| fastp | dnalinux/fastp | Trimming/filtering |
| SPAdes | dnalinux/spades | Bacterial assembly |
| BWA | dnalinux/bwa | Alignment (+ `bwa index`) |
| samtools | dnalinux/samtools | Sort/index BAM, stats |
| Biopython | dnalinux/biopython | Sequence statistics |

**Phase 5 status:** all six tools are **Available** and validated; SPAdes 4.2.0 (synthetic 20 kb assembly) and Biopython 1.88 (sequence statistics) were added in Phase 5.

The UI shows: Available / Disabled by admin / Not yet integrated. Anything not listed is displayed as "Not yet integrated" — never as runnable. Tools needing external databases declare a `requires_reference` hint in the catalog; the plan-check warns honestly if absent (no database registry in the MVP).

**Per-version definition** (in the fixture): name, display name, category, image repo/tag, **pinned digest**, upstream version, entrypoint/argv template, parameter schema (JSON Schema with canonical parameter names), input slot contract, named output-group contract, resource defaults (vCPU, memory GB, wall-time), smoke-test command, support status.

**Input/output contract per version** (the vocabulary that makes plan validation resolvable, exposed read-only via `list_tools`/`get_tool`):

- **Named input slots**: `name`, `required`, optional `required_when` (a small declarative condition on validated parameters, e.g. `{"parameter": "paired_mode", "equals": true}`), `cardinality: one | many`, and a human description. Examples: fastp declares `reads_1` (required, one), `reads_2` (required when paired mode, one), FastQC declares `reads` (required, many); BWA(mem) declares `reads_1`, `reads_2`, `reference` (one each) and `bwa_index` (many).
- **Named output groups**: `name`, `cardinality: one | many`, a path template, and a validation adapter. Adapters compute concrete paths from the validated parameters and input identities. Examples: fastp emits `read_1_out`, `read_2_out`, `report`; bwa(index) emits `bwa_index` (many); bwa(mem) emits `alignment_sam`; samtools(sort) emits `sorted_bam`; samtools(index) emits `bam_index`. Output paths are always inside `results/`, are computed server-side, and are never agent-supplied.
- **Parameter mapping is catalog-owned**: canonical parameter names are validated against the JSON Schema and mapped to argv by the adapter. The LLM never supplies flags, images, or mounts.

Rules kept from the original plan:

- Resolve tags to digests; record tag **and** digest on every run; never use unresolved `latest` as provenance
- Verify host architecture at pull time; honest error otherwise
- Execution uses argv arrays; no shell-string concatenation; the LLM never supplies images, mounts, or flags
- Restricted container config: workspace-only bind mounts, `--userns=keep-id`, per-run resources, network off by default (opt-in per catalog entry), no engine socket mounted
- Smoke tests runnable from Settings; not automated on day one

## 11. Runtime Service: Runs, Validation, and Provenance

The Runtime Service owns every analysis run:

1. Claim a queued step atomically (`UPDATE … WHERE status='queued' … RETURNING`) — SQLite-safe optimistic claiming
2. Verify image availability (pull if needed); record the digest
3. Re-check chained references: for inputs of the form `{"from_step": …, "output": …}`, confirm the producing step completed **and its outputs passed validation**; expand the group, check the consuming slot's cardinality, and replace each reference with the concrete validated artifact paths (a validation failure upstream never silently becomes an input downstream)
4. Build the restricted container config from the validated plan step; execute
5. Stream bounded logs (truncated tail, retention caps) to the DB; coalesce high-volume output into bounded chunks. Each state change and log/artifact event is written as an `EventRecord` outbox row in the same short transaction (§12)
6. On exit, inspect actual container state
7. **Validate outputs**: declared output groups exist in `results/`, are non-empty, and pass the adapter check (e.g., fastqc HTML contains the report title; `samtools quickcheck` on BAM). Exit code zero alone is never success; validation failure is displayed distinctly from execution failure
8. Register artifacts (path, size, format-from-extension for display only, `WorkspaceFile` row), write the provenance record, enqueue the next step or complete the plan

The Runtime Service never broadcasts WebSocket messages itself and never holds a DB transaction across a Podman call. Delivery is the dispatcher's job (§12).

**Runs view**: status, per-step progress, live logs, sanitized parameters, artifacts (download + open in explorer), cancel.

**Provenance record (condensed manifest)** per run: run UUID, workspace, user, tool+version, image tag+digest, catalog revision, inputs (file_id, resolved path, size — plus chained-output source step for chained references), sanitized parameters, resource limits, start/completion times, exit code, per-step validation results, artifacts+sizes, agent-run id (Hermes session id), Tonina revision, application version. Checksums optional this iteration.

**Interruption/recovery (simplified)**: on startup, for every run marked `running`, inspect actual container state (`podman ps -a`/`inspect`). Alive → keep running. Exited → validate outputs if possible, else `failed`. Gone → `interrupted` (outcome unknown), link to logs; the user may rerun manually. **Never automatically rerun.** Browser disconnect never cancels a run. A restored Hermes session is not evidence of container survival (§9.4).

**Phase 5 adoption:** the Runtime Service also re-checks active containers periodically, so a live container that outlives a runtime restart is finalized when it exits (validated/completed or failed) without rerunning it. Host paths are redacted from run errors/log tails; workspace deletion falls back to `podman unshare` for subuid-owned tool outputs.

## 12. Real-Time Communication

Django Channels + WebSockets, authenticated, two endpoints:

```
/ws/chat/{conversation_id}/     # streaming tokens, plan proposals
/ws/runs/{workspace_id}/        # run status, logs, artifacts
```

Events (condensed): `message.delta`, `message.completed`, `plan.proposed`, `approval.required`, `run.started`, `run.log`, `run.step.started`, `run.step.completed`, `run.completed`, `run.failed`, `run.cancelled`, `run.interrupted`, `artifact.created`.

**Phase 2 implementation (chat).** Chat token deltas are produced in the WebSocket consumer and dispatched directly to the conversation group; only the completed message is persisted. The `EventRecord` outbox remains Phase 3 for Runtime Service events. WebSocket origin validation must accept the configured SPA origins: `CSRF_TRUSTED_ORIGINS` plus origins derived from `ALLOWED_HOSTS`. The Vite dev origin carries a port (`http://127.0.0.1:5173`), and Channels' `OriginValidator` rejects a handshake that has no `Origin` header, so browser and test clients must send one.

**Phase 3 implementation (runs outbox).** The Runtime Service writes `EventRecord` rows; `/ws/runs/{workspace_id}/` replays events after `last_seen_seq` and then polls every ~250 ms. This preserves cross-process correctness in Phase 3. The single dispatcher described below remains a Phase 5 scalability optimization (it would avoid one poll loop per client).

**Phase 4 plan cards.** `propose_analysis` stores the plan with its conversation; the chat refetches conversation-scoped plans after the turn and renders review cards. A `plan.proposed` outbox event is not required for Phase 4; the outbox remains the path if live cards during a turn are needed.

**Event delivery across processes (DB outbox).** The Runtime Service is a separate process and cannot touch the ASGI process's in-memory channel layer. Therefore:

- Every persistent event is appended to `EventRecord` (monotonic `seq`, workspace/conversation scope, type, JSON payload, timestamp) in the same short transaction as the state change that produced it. Log chunks are coalesced; raw log retention is bounded separately.
- The ASGI process runs exactly one **dispatcher** task, started at startup, which polls `EventRecord` for `seq > cursor`, publishes each event to the workspace/conversation channel groups, and advances a persisted cursor. Default poll interval ~250 ms (configurable); batches are size-bounded.
- A DB lease row (single-writer token with expiry, renewed by the dispatcher) makes a second dispatcher refuse to start, preserving the single-ASGI-process rule.
- Chat token deltas are produced inside the ASGI process by `ChatService` and dispatched directly for latency; they are not persisted individually (the completed message is). Persistent chat events (`message.completed`, `plan.proposed`, `approval.required`) go through the outbox.
- MCP tool calls run in the ASGI process, so their cards/events dispatch directly. If the MCP server is ever split into its own process, it must use the outbox like the Runtime Service.
- On WebSocket connect the client sends its `last_seen_seq`; the consumer first replays missed events from `EventRecord`, then subscribes to live dispatch. Clients also ignore duplicate `seq` values. History remains re-fetchable from REST; the DB is authoritative.

Heartbeats, reconnect with backoff, and REST re-fetch on reconnect remain. Retention bounds stored logs and outbox events. The dispatcher never blocks the web process: it runs in a bounded background task and does not hold locks across channel sends.

## 13. Backend Architecture and Database Models

```
dnalinux/
├── backend/
│   ├── config/
│   ├── apps/
│   │   ├── accounts/
│   │   ├── workspaces/
│   │   ├── files/                # WorkspaceFile identity, uploads, path safety
│   │   ├── chat/                 # conversations, messages, ChatService
│   │   ├── agent/                # hermes adapter, MCP server, AgentRun
│   │   ├── tool_catalog/
│   │   ├── runs/                 # plans, analysis runs, artifacts, validation
│   │   ├── runtime_service/      # supervision, reconciliation
│   │   ├── inference/            # ollama status (read-only v1)
│   │   └── events/               # channels consumers, EventRecord outbox, dispatcher, dispatch lease
│   ├── services/                 # podman client, catalog loader, validation, plan_builder
│   └── tests/
├── frontend/
├── tool-catalog/                 # tools.yaml fixture (pinned digests, slot/output contracts)
├── deploy/                       # systemd units (django, runtime, hermes-gateway), nginx, install scripts
├── docs/
├── .env.example
└── README.md
```

**Models** (trimmed): `User`, `Workspace`, **`WorkspaceFile`** (UUID `file_id`, workspace, normalized relative path unique per workspace, size, lifecycle `present|missing`, optional checksum, timestamps; §7.1), `Conversation`, `Message` (may carry ordered `WorkspaceFile` references), `AnalysisPlan` (JSON-validated server-built object per §8: agent-proposed subset + server-resolved fields; stores proposal-time resolved inputs including size snapshots, named output groups, chained references), `AnalysisRun`, `RunStep`, `ToolDefinition`, `ToolVersion` (slot + output-group contracts, parameter schema, digest), `RunArtifact`, `AgentRun` (id, conversation, hermes session id, model, status, usage, error, tonina_revision, prompt-template revision), **`EventRecord`** (autoincrement `seq`, scope, type, payload, created_at), **`DispatchLease`** (single-writer dispatcher lease).

UUIDs for external identifiers; indexes; deletion cascades. No S3/sample/reference/workflow/messaging-binding models (§2).

## 14. REST API

```
/api/v1/auth/login/ | logout/ | me/
/api/v1/workspaces/                        # + detail, settings
/api/v1/workspaces/{id}/files/             # + upload/ content/ search/; file actions keyed by file_id
/api/v1/workspaces/{id}/conversations/     # + messages/ (history, REST send fallback), regenerate/
/api/v1/plans/ | plans/{id}/ | plans/{id}/approve/ | plans/{id}/reject/
/api/v1/tools/ | tools/{id}/ | tools/{id}/validate/    # smoke test
/api/v1/runs/ | runs/{id}/ | runs/{id}/logs/ | runs/{id}/artifacts/ | runs/{id}/cancel/
/api/v1/inference/status/
/api/v1/system/status/
```

OpenAPI docs via drf-spectacular; consistent, sanitized errors. File operations address `file_id`; path strings are validated server-side and never trusted as identity.

## 15. Security

- Django auth on REST and WebSockets; CSRF; secure cookies + HTTPS in production; strict CORS; WS origin validation
- Server-side, symlink-safe path resolution; workspace-scoped authorization on every file/run/tool operation. Every `file_id` is authorized to the caller's workspace; cross-workspace IDs are rejected
- Argv-array execution; no shell concatenation; the browser never reaches the Podman socket; the LLM never chooses mounts, images, or flags
- Plans are built from the allowlist; server-resolved fields (digests, output paths) presented in the UI always come from Django, never from model text
- Approval enforcement is backend-only (§8); approvals are never granted by prompt text, skill content, or Hermes configuration
- Treat user files and skill content as untrusted input to prompts; workspace instructions never read from mounted files; never execute skill scripts
- Secrets: Hermes/Ollama configuration (including the Ollama sign-in state) lives outside the DB (Hermes home / env) with restrictive permissions; never returned to the browser; never mounted into containers. This includes the API-server bearer key `API_SERVER_KEY` that Django uses to reach Hermes (§9.1)
- Rootless containers, no engine socket mounted, resource and time limits on every run
- Research platform, not a clinical tool: outputs are never presented as diagnoses or certified conclusions
- Messaging platforms, when added later (§2), must bring their own authorization model (platform-native allowlists/pairing mapped to a DNALinux user/workspace) — this is deferred security design work, not assumed free from Hermes

## 16. Settings and Diagnostics

Tabs: **General** (workspace defaults, limits), **Assistant** (workspace instructions), **Tools** (enable/disable, versions, smoke test, disk usage), **Appearance**, **About & Diagnostics**.

Diagnostics page: Django version; SQLite WAL status/size; Runtime Service status; **Hermes version, gateway status, API-server reachability, configured provider/model**; Tonina revision + enabled skills; **Ollama reachability, sign-in/auth status, model kind (locally pulled vs Ollama-hosted), and tool-calling capability of the selected model** — do not infer presence from Ollama `/v1/models` (Phase 0 saw it list only locally pulled models while the configured `glm-5.3-flash:cloud` was served); report the Hermes-configured provider/model and probe it directly, using `ollama show <model>` for the `tools` capability; Podman version/mode/socket health; catalog revision; WS status and **event-dispatcher lag/lease owner**; file-index reconciliation status (`missing` rows). All sanitized.

## 17. Performance

- Streaming uploads; never read large biological files into application memory; bounded previews; virtualized logs; paginated APIs; lazy explorer loading
- Podman event/poll supervision; a run occupies no web thread; **no Hermes session or token stream is held open for a multi-hour tool run** — the agent polls status through the tools contract (§9.2)
- Event outbox: bounded batch reads by `seq`, coalesced log chunks, retention caps, and a dispatcher that never holds DB locks across channel sends. No unbounded in-memory queue
- **Sequential Runtime Service execution** (effective concurrency 1) and a per-workspace memory ceiling. The planned configurable cap (default 2) is deferred; sequential execution is a stricter limit
- SQLite: single ASGI process, WAL, IMMEDIATE transactions, busy timeout, short transactions, WAL size monitored in diagnostics

## 18. Testing

**Backend (pytest + pytest-django)**: auth/workspace isolation; path authorization; upload conflicts; run lifecycle; step claiming under contention; validation failures (empty/missing outputs); provenance completeness; interruption reconciliation with a fake podman client; MCP tool schemas. **Plan schema**: unknown slot; missing required slot; unmet `required_when`; satisfied `required_when`; extra slot; wrong cardinality after reference expansion; output-group cardinality mismatch; duplicate step id; forward/self/cyclic `from_step`; output name not declared by the producing adapter; agent-supplied `image`/`image_digest`/`outputs` stripped+logged; hinted path ≠ resolved path (reject); same-plan output referenced by path instead of `from_step` (reject); file deleted/missing/resized between proposal and approval (approval fails with re-propose guidance); a chained plan where step 1 validation fails (step 2 never starts, honestly reported); approval-time re-resolution of chained references. **File identity**: upload creates a row; rename preserves `file_id`; delete invalidates a draft plan; external host rename marks the old row `missing` and creates a new `file_id`; cross-workspace `file_id` rejected; `list_files` reconciles and returns IDs. **Catalog tools**: `list_tools`/`get_tool` return exactly the contracts validation enforces (slots, `required_when`, cardinality, output groups). **Events**: outbox ordering; dispatcher resume after restart; lease prevents double dispatch; WS connect replays events after `last_seen_seq`; duplicate seq tolerated.

**Hermes integration (pinned release)**: per §9.5 — session create/restore, streaming, tool calling via MCP including `list_tools`/`get_tool`/`propose_analysis` allowlist behavior, skills from `external_dirs`, gateway-restart reconciliation (no duplicate execution), Ollama-with-tools end-to-end (local or Ollama-hosted).

**Podman integration (opt-in, smoke)**: pull, digest-pin, smoke test, one tiny real analysis for each initial tool; output validation.

**Frontend (Vitest)**: explorer actions keyed by `file_id`; plan review/approval (resolved fields shown from the server-built plan); run rendering; artifact cards; reconnect replay; error states.

**E2E (Playwright)**: login → upload two FASTQs → "check quality and trim" → plan → approve → FastQC then fastp with live logs → validated artifacts → download. Plus: reload mid-run (no duplication, events replay); interrupted-run reconciliation; unsupported-tool honesty check. **Phase 5 implementation:** a Playwright suite (`frontend/e2e`) runs the core UI against a disposable SQLite/workspace root and a fake OpenAI-compatible Hermes server (login, explorer/upload, streaming chat, plan approval → queued run, tool catalog). Real Hermes/Podman flows remain manually verified.

## 19. Implementation Phases

**Phase 0 — Hermes verification (slim)**: pin the release; run the §9.5 checklist; pick the web integration surface (API server vs Python library); document the exit ramp. One week or less of effort; blocks Phase 2. **Status: complete (2026-12-13) — Hermes v1.0.3 pinned; API server selected; see `phase0-verification.md`.**

**Phase 1 — Foundation**: Django + SQLite WAL + auth + workspaces; `WorkspaceFile` identity/lifecycle and file APIs; React shell (layout, theming); file explorer with uploads; canonical paths; settings shell; diagnostics basics.

**Phase 2 — Web chat**: Ollama daemon configured (locally-pulled or Ollama-hosted model, with honest auth/reachability status); Hermes gateway (API server) wired to `ChatService`; streaming, conversations persistence; provider/model status (read-only). **Status: complete (2026-12-13) — see `phase2-status.md`.**

**Phase 3 — Execution**: catalog fixture (digests + slot/output contracts) + loader; plan_builder with the §8 allowlist/validation flow; Podman client; Runtime Service; event outbox + ASGI dispatcher; plans, approval flow, runs UI, logs, artifacts, validation, provenance; FastQC, fastp, BWA, samtools validated end-to-end (SPAdes, Biopython next). **Status: complete (2026-12-13) — see `phase3-status.md`; the runs outbox uses per-connection replay+poll in this phase.**

**Phase 4 — Agent tools, plans, skills**: DNALinux MCP server; agent tool set including `list_tools`/`get_tool`; plan-aware prompting (catalog vocabulary, never authoritative over the catalog); SOUL.md/workspace-instruction wiring; Tonina pinned via `external_dirs`; enabled-skill subset; unsupported-tool honesty. **Status: complete (2026-12-13) — see `phase4-status.md`; stdio MCP server (eleven tools, including `list_skills`), MCP-only api_server toolset, conversation-linked plans, and all 39 skills enabled by default (restrictable).**

**Phase 5 — Production readiness**: interruption/reconciliation polish; WS reconnect/replay hardening; security review; full test suite; E2E; install docs; remaining tools validated. **Status: complete (2026-12-13) — systemd/nginx/install/backup, adoption/retention, all six tools, Playwright E2E, security review, and known-limitations docs; see `phase5-status.md`.**

Adding messaging later is deliberately cheap and additive, not a Phase 5 work item: it consists of enabling a Hermes platform adapter, a pairing/permission mapping to a DNALinux user, and notification wiring — planned as its own mini-project when you get there (§2).

## 20. Deliverables

1. Django backend + React frontend (functional; no mockups)
2. Models/migrations, including `WorkspaceFile` identity and lifecycle; catalog fixture (pinned digests, slot/output contracts)
3. Plan builder + validation flow (allowlist, resolution, `required_when`, cardinality, approve-time re-resolution)
4. Runtime Service (Podman execution, chained-input enforcement, validation, provenance, reconciliation) + event outbox and ASGI dispatcher
5. Hermes adapter + DNALinux MCP server (including catalog discovery); pinned Hermes install/config; pinned Tonina revision
6. Chat with plans, approvals, streaming (web)
7. File explorer with uploads, canonical paths, and stable file identity
8. Diagnostics page + system status API
9. Real-integration tests (Hermes, Podman, Ollama) + unit/frontend/E2E tests
10. systemd/nginx deployment units; `.env.example`
11. README: prerequisites, install (Ollama daemon with a locally-pulled or Ollama-hosted model, Hermes pin, gateway, Podman rootless, service user), first user, workspace creation, tools, backup/restore, limitations
12. Known-limitations and deferred-features doc (§2 as source, including the messaging-readiness note)

## 21. Acceptance Criteria

**Scenario 1 — FASTQ QC and trim (core loop).** Login → workspace → upload `sample_R1/R2.fastq.gz` → add both to chat → "check quality and trim." The agent discovers the enabled catalog with `list_tools`, proposes a FastQC + fastp plan using the returned slots (`reads`; `reads_1`/`reads_2`) and file references by `file_id`. The server-built plan shows real versions, digests, and resolved input paths. Approve. Runtime Service runs FastQC then fastp under rootless Podman with live logs. Outputs validated (fastqc HTML parses; clean FASTQs non-empty) and appear in the explorer. Provenance records resolved inputs (file_id, path, size), digests, parameters, exit codes, per-step validation results, Hermes session, Tonina revision.

**Scenario 2 — Long assembly survives reload and gateway restart.** SPAdes requested; approved; runs asynchronously. Browser closed — run continues. Gateway restarted mid-run — the session resumes; **the run is reconciled from actual container state** (running/completed/failed/interrupted) and no duplicate SPAdes copy starts. On reconnect, the UI replays missed run events from the outbox (no lost completion state).

**Scenario 3 — Multi-step alignment with chaining.** Reference FASTA + trimmed read pair → sorted, indexed BAM. The plan contains ordered, named steps: `bwa index` (`bwa_index` output group) → `bwa mem` (consumes `read_1_out`/`read_2_out` and `bwa_index` via `{"from_step": …}`) → `samtools sort` → `samtools index`; slot/output cardinalities are validated, per-step validation gates the next step, and chained references are re-checked against validated outputs before consumption. Provenance records all steps and every chained output source.

**Scenario 4 — Honesty and limits.** A non-integrated tool is explained as unavailable, never simulated. A run failing validation (e.g., empty assembly output) shows failed-with-reason, never success. A request exceeding workspace memory limits returns an actionable error (reduce scope / edit parameters). A fabricated-by-the-model QC number is impossible to surface: the UI only ever shows server-built plans and summaries generated from validated outputs — including digest fields, which the model cannot set. A file renamed externally is reported as missing rather than silently consumed under its old identity.

## 22. Instructions for the Coding Agent

Priorities: correct execution, scientific honesty, workspace isolation, maintainability, researcher UX.

Do not:

- Use fake AI responses, fabricate results, or create non-functional run buttons
- Show success when validation failed, or green indicators merely because a container exited zero
- Implement deferred features (§2): S3, Batch, terminal, format detection/editing, samples, reference registries, messaging platforms/notifications, cron jobs, per-workspace models
- Let Hermes, the browser, or any client reach the Podman socket or construct container arguments; all execution flows through the Runtime Service with argv arrays
- Trust the model with server-resolved plan fields: build plans from the §8 allowlist only (agent never supplies images, digests, output paths, or slot names); strip + log violations
- Derive file identity from a path or let the agent mint `file_id`s; identities come only from `WorkspaceFile` rows and are surfaced by `list_files`/`get_artifacts`
- Broadcast Runtime Service events as if the channel layer were process-shared; use the `EventRecord` outbox and the single dispatcher (§12)
- Invent Hermes APIs or treat documentation-derived behavior as verified without the Phase 0 checklist; if the pinned release fails a check, use the documented decision rule/exit ramp rather than improvising
- Start duplicate runs on reconnect, reload, or gateway/service restart; reconcile from actual state first
- Add Redis, Celery, PostgreSQL, multiple ASGI processes against SQLite, or execute skill scripts
- Treat a restored Hermes session as evidence that a tool run survived

Ship Phase 3 completely solid before expanding the tool catalog. Prefer a small set of fully working tools over a broad, half-working one. When something is unsupported, document it in the limitations file and reflect it honestly in the UI.
