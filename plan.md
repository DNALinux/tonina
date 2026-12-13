# Project: DNALinux — AI-Powered Bioinformatics Workspace (MVP)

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
- **Hermes Agent** (pinned release from the official `NousResearch/hermes-agent` repo) as the assistant runtime
- Ollama (installed locally) as the LLM provider for Hermes; no cloud API keys required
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
                            Ollama (localhost:11434)
```

- Django + Channels + Nginx behind systemd; single ASGI process
- **Runtime Service**: supervised process (Django management command) that claims and supervises AnalysisRuns by polling SQLite; never holds DB transactions across Podman calls
- **Hermes Gateway**: `hermes gateway` as a systemd service. Enabled surface: the **API server** (OpenAI-compatible HTTP, bound to localhost) — the web-chat path. Skills load from the pinned Tonina revision via `skills.external_dirs`. Messaging platform adapters are simply not enabled in the MVP and can be added later (§2)
- Tool images pulled from the `dnalinux` Docker Hub namespace via the OCI registry protocol; tags resolved to immutable digests
- Host storage: `~/DNALinuxWorkspaces/<workspace-uuid>/{data,references,results,scripts,runs}`; bind-mounted into containers at `/workspace` with `--userns=keep-id`
- Ollama at `http://127.0.0.1:11434`; Hermes configured to use it as provider (documented local Ollama path)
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

## 8. Assistant Chat and Analysis Plans

**Chat**: conversation list (new, rename, delete, search), persisted messages (Django is authoritative; Hermes session IDs are references), streaming tokens, stop generation, regenerate, copy, Markdown with highlighting, links to runs/artifacts. Model selector shows Hermes's configured provider/model (read-only status in v1; §9.1). Keyboard: Enter send, Shift+Enter newline, Esc stop.

**Analysis plans.** For execution-oriented requests, the assistant proposes a **reviewable plan**. Django builds the authoritative, server-validated plan **from an allowlist of agent-proposed fields** (§9.2); the agent never supplies server-resolved data.

**Field ownership:**

| Field | Owner |
| --- | --- |
| `goal`, `steps[].id`, `tool_version_id`, `parameters`, `inputs` (slots → references) | **Agent-proposed** |
| `display`, `image`, `image_digest` | **Server-resolved** from the catalog via `tool_version_id` — never agent-supplied |
| Slot names (`reads_1`, `reads_2`, `reference`, …), slot `required`/`cardinality` | **Catalog-defined** (§10 input contract); the agent can only *fill* declared slots |
| `outputs` (named output groups and their result paths) | **Server/adapter-computed** from the tool adapter contract + parameters |
| Input `file_id` | **Authoritative identifier**; `path` is an agent-supplied hint that must match re-resolution at approval |

**The two reference forms (the only valid input values):**

```json
{ "file_id": "uuid", "path": "workspace-relative/path" }        // file reference
{ "from_step": "s_idx", "output": "bwa_index" }                 // step-output reference
```

A slot holds either one reference or a list of references, matching the tool's declared slot `cardinality` (see §10). Plans store what the server built; a card in the UI shows the reviewed plan with resolved fields.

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
      "parameters": { "--qualified_quality_phred": 20 },
      "inputs": {
        "reads_1": { "file_id": "uuid-R1", "path": "data/sample_R1.fastq.gz" },
        "reads_2": { "file_id": "uuid-R2", "path": "data/sample_R2.fastq.gz" }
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

**Example — chained steps (index → align, Scenario 3):** a later step consumes an earlier one's named outputs:

```json
{
  "id": "s_align",
  "tool_version_id": "uuid-bwa-0.7.17",
  "display": "BWA 0.7.17 (mem) · dnalinux/bwa@sha256:…",
  "image": "dnalinux/bwa",
  "image_digest": "sha256:…",
  "parameters": { "mode": "mem" },
  "inputs": {
    "reads_1":   { "file_id": "uuid-cleanR1", "path": "results/fastp/R1.clean.fq.gz" },
    "reads_2":   { "file_id": "uuid-cleanR2", "path": "results/fastp/R2.clean.fq.gz" },
    "reference": { "file_id": "uuid-ref", "path": "references/ref.fasta" },
    "bwa_index": [ { "from_step": "s_idx", "output": "bwa_index" } ]
  },
  "outputs": { "sorted_bam": ["results/align/sample.sorted.bam"] }
}
```

**Plan-validation flow** (the authoritative rules):

1. **Build from allowlist**: the server constructs the plan from `tool_version_id`, `parameters`, `inputs`, `steps[].id` only. Server-owned fields emitted by the agent (`image`, `image_digest`, `outputs`, invented slots) are **stripped and logged** — never trusted, never displayed.
2. **Resolve**: `tool_version_id` → catalog version (display, image, tag→digest); each `file_id` → FileReference (resolved path, size, workspace ownership); each `from_step/output` → a named output group of an **earlier** step. Unknown slots, missing required slots, extra slots, unresolved IDs, duplicate step IDs, or a hint path that doesn't match resolution → **rejected with a specific error**.
3. **Approve-time re-resolution**: every `file_id` is re-resolved against the current workspace at approval; a file that has moved, been deleted, or changed size since the proposal invalidates the plan ("re-propose with current files") — no silent substitution. Chained references are re-checked against the producing step just before that step starts.
4. **Provenance** records every resolved input (file_id, resolved path, size) and every chained output source.

Other rules (unchanged): parameters validated against the tool's parameter schema; the agent cannot execute anything — runs start **only** through the authorized Django `approve` endpoint after explicit user approval; single permission mode: **ask before running**; plans render as structured cards with an edit-parameters dialog, Approve/Reject; large data is never injected into model context — only names, sizes, and user labels are sent.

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

**Model configuration (v1)**: Hermes is configured once (by install docs) to use local Ollama. The DNALinux UI displays the configured provider/model read-only. Per-workspace model selection is deferred (§2).

## 9.2 DNALinux Agent Tools (the Single Tool Surface)

Expose exactly these DNALinux tools to Hermes via the **DNALinux MCP server** (configured in Hermes through its documented MCP mechanism), authorized server-side to the active user's workspace:

```
list_files(path?)
read_text_file(path, max_bytes)      # bounded, text files only
propose_analysis(plan_json)          # built from the allowlist, validated, surfaced for approval
start_analysis(plan_id)              # only permitted after user approval
get_run_status(run_id)
get_run_logs(run_id, tail)
get_artifacts(run_id)
get_skill(name)                      # optional fallback; native loading is primary (§9.3)
```

The `propose_analysis` input is the **agent-proposed subset only**: `goal`, ordered `steps` with `id`, `tool_version_id`, `parameters`, and `inputs` keyed by catalog slot names using exactly the two reference forms in §8. Anything else is rejected/stripped server-side.

The agent must not: invoke Podman or a shell, construct container arguments, reach outside the authorized workspace, receive credentials, or bypass approval. Permissions are enforced in Django services, not in prompts or Hermes configuration.

Agent tool activity is rendered as cards (tool name, purpose, status, sanitized parameters — e.g., the `propose_analysis` card becomes the interactive plan review).

## 9.3 Skills and Tonina

- Pin the Tonina revision (a tagged repo checkout); register it with Hermes via `skills.external_dirs` so SKILL.md files load natively (progressive disclosure, slash commands) — the plan needs **no** custom loader
- Record, in every `AgentRun`, which Hermes session ran and the Tonina revision visible to it
- Standing rules from the original plan, verbatim in spirit:
  - A skill is **guidance, never an authorization policy**; it does not prove an image is installed or healthy
  - Skill scripts are **never executed**; skill guidance is translated into reviewed `tool-catalog` definitions only
  - Not all Tonina skills are enabled on day one; enable a reviewed subset (quality-control, assembly, alignment guidance)
- Per-workspace instructions (from Django) are injected in the system context alongside Hermes's configured SOUL.md — which DNALinux provisions minimally (agent identity + scientific-restraint rules: interpretation is not proof; never claim results absent from outputs)

## 9.4 Session Persistence — Honest Boundaries

- Django persists all messages; Hermes session IDs are **references**, and `AgentRun` records the mapping
- Session persistence does not prove process survival: after a gateway restart, sessions resume as sessions (documented Hermes behavior) while any *tool runs* — which the Runtime Service owns and recovers independently — are reconciled from actual runtime state (§11). Never treat a restored Hermes session as evidence that a container kept running

## 9.5 Phase 0 Verification Checklist (against the pinned release)

Verify — with real integration tests, not documentation inference:

- Session creation/restoration and streaming on the **API server** and, if needed, the **Python library**
- Tool-calling through the DNALinux MCP server (list files, propose/start/status)
- Skills from `external_dirs` (pinned Tonina) appear and load; slash commands work
- Gateway restart behavior: sessions reconnect; open tool calls are marked and resumed or failed honestly; no duplicate execution results
- Ollama-as-provider works end-to-end, including tool calling with the selected model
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

The UI shows: Available / Disabled by admin / Not yet integrated. Anything not listed is displayed as "Not yet integrated" — never as runnable. Tools needing external databases declare a `requires_reference` hint in the catalog; the plan-check warns honestly if absent (no database registry in the MVP).

**Per-version definition** (in the fixture): name, display name, category, image repo/tag, **pinned digest**, upstream version, entrypoint/argv template, parameter schema (JSON Schema), input contract (files/pairs), expected outputs (paths + non-empty + optional adapter parse hook), resource defaults (vCPU, memory GB, wall-time), smoke-test command, support status.

**Input/output contract per version** (the vocabulary that makes plan validation resolvable):

- **Named input slots** with `required` flag and `cardinality: one | many` — e.g. fastp declares `reads_1` (required, one), `reads_2` (required for paired mode, one), FastQC declares `reads` (required, many); BWA(sam) declares `reads_1`, `reads_2`, `reference` (one each) and `bwa_index` (many)
- **Named output groups** with names the adapter computes from the parameter schema — e.g. fastp emits `read_1_out`, `read_2_out`, `report`; bwa(index) emits `bwa_index`; bwa(mem) emits `sorted_bam`. Output paths are always inside `results/` and are computed server-side, never agent-supplied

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
3. Re-check chained references: for inputs of the form `{"from_step": …, "output": …}`, confirm the producing step completed **and its outputs passed validation**; replace each reference with the concrete validated artifact paths (a validation failure upstream never silently becomes an input downstream)
4. Build the restricted container config from the validated plan step; execute
5. Stream bounded logs (truncated tail, retention caps) to the DB; WS clients pick them up
6. On exit, inspect actual container state
7. **Validate outputs**: declared output groups exist in `results/`, are non-empty, and pass the adapter check (e.g., fastqc HTML contains the report title; `samtools quickcheck` on BAM). Exit code zero alone is never success; validation failure is displayed distinctly from execution failure
8. Register artifacts (path, size, format-from-extension for display only), write the provenance record, emit WS events, queue the next step or complete the plan

**Runs view**: status, per-step progress, live logs, sanitized parameters, artifacts (download + open in explorer), cancel.

**Provenance record (condensed manifest)** per run: run UUID, workspace, user, tool+version, image tag+digest, catalog revision, inputs (file_id, resolved path, size — plus chained-output source step for chained references), sanitized parameters, resource limits, start/completion times, exit code, per-step validation results, artifacts+sizes, agent-run id (Hermes session id), Tonina revision, application version. Checksums optional this iteration.

**Interruption/recovery (simplified)**: on startup, for every run marked `running`, inspect actual container state (`podman ps -a`/`inspect`). Alive → keep running. Exited → validate outputs if possible, else `failed`. Gone → `interrupted` (outcome unknown), link to logs; the user may rerun manually. **Never automatically rerun.** Browser disconnect never cancels a run. A restored Hermes session is not evidence of container survival (§9.4).

## 12. Real-Time Communication

Django Channels + WebSockets, authenticated, two endpoints:

```
/ws/chat/{conversation_id}/     # streaming tokens, plan proposals
/ws/runs/{workspace_id}/        # run status, logs, artifacts
```

Events (condensed): `message.delta`, `message.completed`, `plan.proposed`, `approval.required`, `run.started`, `run.log`, `run.step.started`, `run.step.completed`, `run.completed`, `run.failed`, `run.cancelled`, `run.interrupted`, `artifact.created`.

In-process dispatch for connected clients; DB polling (configurable interval) in the Runtime Service for state changes. Heartbeats, reconnect with backoff, history re-fetched from REST on reconnect. DB is authoritative. Retention bounds stored logs.

## 13. Backend Architecture and Database Models

```
dnalinux/
├── backend/
│   ├── config/
│   ├── apps/
│   │   ├── accounts/
│   │   ├── workspaces/
│   │   ├── files/
│   │   ├── chat/                # conversations, messages, ChatService
│   │   ├── agent/               # hermes adapter (API-server/Python-API), MCP server, AgentRun
│   │   ├── tool_catalog/
│   │   ├── runs/                # plans, analysis runs, artifacts, validation
│   │   ├── runtime_service/     # supervision, reconciliation
│   │   ├── inference/           # ollama status (read-only v1)
│   │   └── events/              # channels consumers, event records
│   ├── services/                # podman client, catalog loader, validation, plan_builder
│   └── tests/
├── frontend/
├── tool-catalog/                # tools.yaml fixture (pinned digests, slot contracts)
├── deploy/                      # systemd units (django, runtime, hermes-gateway), nginx, install scripts
├── docs/
├── .env.example
└── README.md
```

**Models** (trimmed): `User`, `Workspace`, `Conversation`, `Message`, `AnalysisPlan` (JSON-validated server-built object per §8: agent-proposed subset + server-resolved fields; stores resolved inputs, named output groups, chained references), `AnalysisRun`, `RunStep`, `ToolDefinition`, `ToolVersion` (including slot contract), `RunArtifact`, `AgentRun` (id, conversation, hermes session id, model, status, usage, error, tonina_revision, prompt-template revision), `EventRecord`.

UUIDs for external identifiers; indexes; deletion cascades. No S3/sample/reference/workflow/messaging-binding models (§2).

## 14. REST API

```
/api/v1/auth/login/ | logout/ | me/
/api/v1/workspaces/                        # + detail, settings
/api/v1/workspaces/{id}/files/             # + upload/ content/ search/
/api/v1/workspaces/{id}/conversations/     # + messages/
/api/v1/plans/ | plans/{id}/ | plans/{id}/approve/ | plans/{id}/reject/
/api/v1/tools/ | tools/{id}/ | tools/{id}/validate/    # smoke test
/api/v1/runs/ | runs/{id}/ | runs/{id}/logs/ | runs/{id}/artifacts/ | runs/{id}/cancel/
/api/v1/inference/status/
/api/v1/system/status/
```

OpenAPI docs via drf-spectacular; consistent, sanitized errors.

## 15. Security

- Django auth on REST and WebSockets; CSRF; secure cookies + HTTPS in production; strict CORS; WS origin validation
- Server-side, symlink-safe path resolution; workspace-scoped authorization on every file/run/tool operation
- Argv-array execution; no shell concatenation; the browser never reaches the Podman socket; the LLM never chooses mounts, images, or flags
- Plans are built from the allowlist; server-resolved fields (digests, output paths) presented in the UI always come from Django, never from model text
- Approval enforcement is backend-only (§8); approvals are never granted by prompt text, skill content, or Hermes configuration
- Treat user files and skill content as untrusted input to prompts; workspace instructions never read from mounted files; never execute skill scripts
- Secrets: Hermes/Ollama configuration lives outside the DB (Hermes home / env) with restrictive permissions; never returned to the browser; never mounted into containers
- Rootless containers, no engine socket mounted, resource and time limits on every run
- Research platform, not a clinical tool: outputs are never presented as diagnoses or certified conclusions
- Messaging platforms, when added later (§2), must bring their own authorization model (platform-native allowlists/pairing mapped to a DNALinux user/workspace) — this is deferred security design work, not assumed free from Hermes

## 16. Settings and Diagnostics

Tabs: **General** (workspace defaults, limits), **Assistant** (workspace instructions), **Tools** (enable/disable, versions, smoke test, disk usage), **Appearance**, **About & Diagnostics**.

Diagnostics page: Django version; SQLite WAL status/size; Runtime Service status; **Hermes version, gateway status, API-server reachability, configured provider/model**; Tonina revision + enabled skills; Ollama reachability + tool-calling capability of the selected model; Podman version/mode/socket health; catalog revision; WS status. All sanitized.

## 17. Performance

- Streaming uploads; never read large biological files into application memory; bounded previews; virtualized logs; paginated APIs; lazy explorer loading
- Podman event/poll supervision; a run occupies no web thread; **no Hermes session or token stream is held open for a multi-hour tool run** — the agent polls status through the tools contract (§9.2)
- Concurrent-run cap (configurable, default 2) and a per-workspace memory ceiling
- SQLite: single ASGI process, WAL, IMMEDIATE transactions, busy timeout, short transactions, WAL size monitored in diagnostics

## 18. Testing

**Backend (pytest + pytest-django)**: auth/workspace isolation; path authorization; upload conflicts; run lifecycle; step claiming under contention; validation failures (empty/missing outputs); provenance completeness; interruption reconciliation with a fake podman client; MCP tool schemas. **Plan schema (new)**: unknown slot; missing required slot; extra slot; wrong cardinality; duplicate step id; forward/self/cyclic `from_step`; output name not declared by the producing adapter; agent-supplied `image`/`image_digest`/`outputs` stripped+logged; hinted path ≠ resolved path (reject); file deleted or resized between proposal and approval (approval fails with re-propose guidance); a chained plan where step 1 validation fails (step 2 never starts, honestly reported); approval-time re-resolution of chained references.

**Hermes integration (pinned release)**: per §9.5 — session create/restore, streaming, tool calling via MCP (including `propose_analysis` allowlist behavior), skills from `external_dirs`, gateway-restart reconciliation (no duplicate execution), Ollama-with-tools end-to-end.

**Podman integration (opt-in, smoke)**: pull, digest-pin, smoke test, one tiny real analysis for each initial tool; output validation.

**Frontend (Vitest)**: explorer actions, plan review/approval (resolved fields shown from the server-built plan), run rendering, artifact cards, error states.

**E2E (Playwright)**: login → upload two FASTQs → "check quality and trim" → plan → approve → FastQC then fastp with live logs → validated artifacts → download. Plus: reload mid-run (no duplication); interrupted-run reconciliation; unsupported-tool honesty check.

## 19. Implementation Phases

**Phase 0 — Hermes verification (slim)**: pin the release; run the §9.5 checklist; pick the web integration surface (API server vs Python library); document the exit ramp. One week or less of effort; blocks Phase 2.

**Phase 1 — Foundation**: Django + SQLite WAL + auth + workspaces; React shell (layout, theming); file explorer with uploads; canonical paths; settings shell; diagnostics basics.

**Phase 2 — Web chat**: Ollama install/config; Hermes gateway (API server) wired to `ChatService`; streaming, conversations persistence; provider/model status (read-only).

**Phase 3 — Execution**: catalog fixture (digests + slot/output contracts) + loader; plan_builder with the §8 allowlist/validation flow; Podman client; Runtime Service; plans, approval flow, runs UI, logs, artifacts, validation, provenance; FastQC, fastp, BWA, samtools validated end-to-end (SPAdes, Biopython next).

**Phase 4 — Agent tools, plans, skills**: DNALinux MCP server; agent tool set (propose/start/status); plan-aware prompting (slot vocabulary); SOUL.md/workspace-instruction wiring; Tonina pinned via `external_dirs`; enabled-skill subset; unsupported-tool honesty.

**Phase 5 — Production readiness**: interruption/reconciliation polish; security review; full test suite; E2E; install docs; remaining tools validated.

Adding messaging later is deliberately cheap and additive, not a Phase 5 work item: it consists of enabling a Hermes platform adapter, a pairing/permission mapping to a DNALinux user, and notification wiring — planned as its own mini-project when you get there (§2).

## 20. Deliverables

1. Django backend + React frontend (functional; no mockups)
2. Models/migrations; catalog fixture (pinned digests, slot/output contracts)
3. Plan builder + validation flow (allowlist, resolution, approve-time re-resolution)
4. Runtime Service (Podman execution, chained-input enforcement, validation, provenance, reconciliation)
5. Hermes adapter + DNALinux MCP server; pinned Hermes install/config; pinned Tonina revision
6. Chat with plans, approvals, streaming (web)
7. File explorer with uploads and canonical paths
8. Diagnostics page + system status API
9. Real-integration tests (Hermes, Podman, Ollama) + unit/frontend/E2E tests
10. systemd/nginx deployment units; `.env.example`
11. README: prerequisites, install (Ollama, Hermes pin, gateway, Podman rootless, service user), first user, workspace creation, tools, backup/restore, limitations
12. Known-limitations and deferred-features doc (§2 as source, including the messaging-readiness note)

## 21. Acceptance Criteria

**Scenario 1 — FASTQ QC and trim (core loop).** Login → workspace → upload `sample_R1/R2.fastq.gz` → add both to chat → "check quality and trim." Agent proposes a FastQC + fastp plan using catalog slots (`reads`; `reads_1`/`reads_2`) with file references by `file_id`. The server-built plan shows real versions, digests, and resolved input paths. Approve. Runtime Service runs FastQC then fastp under rootless Podman with live logs. Outputs validated (fastqc HTML parses; clean FASTQs non-empty) and appear in the explorer. Provenance records resolved inputs (file_id, path, size), digests, parameters, exit codes, per-step validation results, Hermes session, Tonina revision.

**Scenario 2 — Long assembly survives reload and gateway restart.** SPAdes requested; approved; runs asynchronously. Browser closed — run continues. Gateway restarted mid-run — the session resumes; **the run is reconciled from actual container state** (running/completed/failed/interrupted) and no duplicate SPAdes copy starts.

**Scenario 3 — Multi-step alignment with chaining.** Reference FASTA + trimmed read pair → sorted, indexed BAM. The plan contains ordered, named steps: `bwa index` (`bwa_index` output group) → `bwa mem` (consumes `bwa_index` via `{"from_step": …}`) → `samtools sort` → `samtools index`; per-step validation gates the next step, and chained references are re-checked against validated outputs before consumption. Provenance records all steps and every chained output source.

**Scenario 4 — Honesty and limits.** A non-integrated tool is explained as unavailable, never simulated. A run failing validation (e.g., empty assembly output) shows failed-with-reason, never success. A request exceeding workspace memory limits returns an actionable error (reduce scope / edit parameters). A fabricated-by-the-model QC number is impossible to surface: the UI only ever shows server-built plans and summaries generated from validated outputs — including digest fields, which the model cannot set.

## 22. Instructions for the Coding Agent

Priorities: correct execution, scientific honesty, workspace isolation, maintainability, researcher UX.

Do not:

- Use fake AI responses, fabricate results, or create non-functional run buttons
- Show success when validation failed, or green indicators merely because a container exited zero
- Implement deferred features (§2): S3, Batch, terminal, format detection/editing, samples, reference registries, messaging platforms/notifications, cron jobs, per-workspace models
- Let Hermes, the browser, or any client reach the Podman socket or construct container arguments; all execution flows through the Runtime Service with argv arrays
- Trust the model with server-resolved plan fields: build plans from the §8 allowlist only (agent never supplies images, digests, output paths, or slot names); strip + log violations
- Invent Hermes APIs or treat documentation-derived behavior as verified without the Phase 0 checklist; if the pinned release fails a check, use the documented decision rule/exit ramp rather than improvising
- Start duplicate runs on reconnect, reload, or gateway/service restart; reconcile from actual state first
- Add Redis, Celery, PostgreSQL, multiple ASGI processes against SQLite, or execute skill scripts
- Treat a restored Hermes session as evidence that a tool run survived

Ship Phase 3 completely solid before expanding the tool catalog. Prefer a small set of fully working tools over a broad, half-working one. When something is unsupported, document it in the limitations file and reflect it honestly in the UI.
