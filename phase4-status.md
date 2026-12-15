# Phase 4 — Agent tools, plans, skills (status)

**Date:** 2026-12-13

## Implemented

**DNALinux MCP server (stdio)**
- `manage.py run_mcp_server` — a Django management command speaking
  newline-delimited JSON-RPC (MCP stdio) to Hermes. It runs as one configured
  DNALinux user (`--user-id` / `DNALINUX_MCP_USER_ID`) and authorizes every
  workspace, plan, and run against that user.
- Tools exposed (12):
  - `list_files(path?)` — file_id/path/kind/size/lifecycle; listing reconciles
  - `list_tools()` — enabled runnable tool versions with slots/output groups
  - `get_tool(tool_version_id)` — parameter schema, slots, cardinality,
    `required_when`, output groups, support status
  - `read_text_file(path, max_bytes)` — bounded text only; no host paths
  - `write_text_file(path, content)` — create/replace a bounded UTF-8 text file
    (e.g. `samples.tsv`, `markers.tsv`) and register it with a `file_id`
  - `propose_analysis(plan, workspace_id?, conversation_id?)` — server-built and
    validated plan; stripped fields reported; never runs anything
  - `start_analysis(plan_id)` — report-only: approval + run state; never starts
  - `get_run_status(run_id)`, `get_run_logs(run_id, tail)`,
    `get_artifacts(run_id)` — workspace-authorized, honest state
  - `list_skills()` — authoritative enabled-skill names, descriptions, categories,
    and count (added in rev8; `list_tools` is not a skill list)
  - `get_skill(name)` — enabled Tonina skill guidance only; skill scripts are
    never executed (native skill loading remains primary)
- Tool errors are structured; the server never crashes on a bad call and logs
  diagnostics to stderr (stdout is the protocol stream).

**Hermes integration**
- Registered with Hermes via `hermes mcp add dnalinux --command <venv python>
  --args <manage.py> run_mcp_server --user-id <id> --workspace-id <uuid>`.
- `platform_toolsets.api_server: [dnalinux]` — the API-server platform exposes
  the DNALinux MCP server only; all Hermes built-in toolsets remain disabled.
- **All skills in `skills/hermes` are available by default** (updated
  2026-12-13). `DNALINUX_ENABLED_SKILLS=*` enables every skill for the chat
  prompt and `get_skill`; the Hermes platform blacklist was removed. A
  comma-separated `DNALINUX_ENABLED_SKILLS` list can still restrict the
  prompt/`get_skill`, mirrored in `skills.platform_disabled.api_server`.
- Chat system prompt now includes the active workspace id, conversation id,
  tool-use rules (`propose_analysis` never runs; `start_analysis` never
  approves), the enabled-skill list, and the reviewed scientific-restraint
  rules.

**Web UI**
- `propose_analysis` attaches plans to the conversation; the chat renders
  conversation-scoped plan cards with a direct Review link.
- Plans page accepts `/plans?plan=<id>` deep links from the chat.

## Verification

- **Backend: 95 pytest tests pass**, including MCP protocol initialize/
  tools-list/tools-call, stdio loop, file listing with IDs, catalog discovery,
  bounded/binary/traversal-safe text reads, plan proposal + specific validation
  errors, conversation linkage, `start_analysis` never starting a run, run
  status/logs/artifacts authorization, workspace isolation, and the reviewed
  skill subset.
- **Frontend: 15 Vitest tests pass**; build succeeds.
- **Live Hermes integration (glm-5.3-flash:cloud):**
  - `hermes mcp get dnalinux --probe` discovered all 12 tools, including `write_text_file` and `list_skills`.
  - The agent called `tool_describe`/`tool_call` for `list_tools` and correctly
    reported 6 runnable versions (FastQC, fastp, BWA index/mem, samtools
    sort/index).
  - Through the Django chat path, the agent inspected `data/`, called
    `propose_analysis`, corrected a first rejected proposal (plain-string
    references), and produced a plan linked to the conversation, explicitly
    stating it was proposed/awaiting approval and had not run.
  - The plan was approved through the API, executed by the Runtime Service
    (FastQC, 4 artifacts), and the agent then used `get_run_status`/
    `get_artifacts` to report completed status, six passing validation checks,
    artifact paths/sizes/file_ids, and labeled its only observation as
    interpretation.

## Deployment note

The live test registration used a temporary test user and was removed afterward.
Register the real user/workspace at deployment:

```bash
hermes mcp add dnalinux \
  --command /home/ubuntu/tonina/.venv/bin/python \
  --args /home/ubuntu/tonina/backend/manage.py run_mcp_server \
         --user-id <dnalinux-user-id> \
         --workspace-id <default-workspace-uuid>
```

Then ensure `platform_toolsets.api_server: [dnalinux]` and restart the Hermes
gateway. All skills are enabled by default; if you configure a restricted
subset, mirror it in `skills.platform_disabled.api_server`. The MCP user must be
the same DNALinux user who uses the web workspace.

## Known limitations / follow-ups

- One MCP server acts as one configured DNALinux user (single-user MVP).
  Multi-user deployment needs one gateway/profile per user or a per-request
  authenticated MCP transport; this is deferred with multi-user hardening.
- Transport is stdio (the Hermes-verified path), not an ASGI/HTTP MCP endpoint.
  The OS user boundary plus per-call authorization is the security model.
- Plan cards appear after the turn completes (conversation-scoped plans query);
  there is no `plan.proposed` streaming event during a turn. The outbox is the
  path if real-time cards are required later.
- Approval remains UI-only by design; neither `propose_analysis` nor
  `start_analysis` can approve or run.
- All native Tonina skills are enabled by default; a deployment may restrict
  them via `DNALINUX_ENABLED_SKILLS` plus the Hermes platform-disabled list.
- No automated Playwright/agent E2E yet; the MCP unit tests plus the live
  integration run above cover the path.
