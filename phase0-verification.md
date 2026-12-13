# Phase 0 — Hermes Verification (results)

**Date:** 2026-12-13
**Pinned release:** Hermes Agent **v1.0.3 (2026.9.24)**, local commit **`0d1146454c1f`**
**Install:** git at `/home/ubuntu/.hermes/hermes-agent`, Python 3.14.9
**Provider:** Ollama daemon at `http://127.0.0.1:11434/v1` (Ollama sign-in; no provider API keys)
**Model:** `glm-5.3-flash:cloud` (Ollama-hosted cloud model; 1,048,576-token context; capabilities reported by `ollama show`: completion, thinking, **tools**, vision)
**Install command:** `ollama launch hermes --model glm-5.3-flash:cloud --config -y`

## Decision

**The Hermes API server is the Phase 0 choice for the web-chat path.** Every §9.5 check passed;
the Python-library fallback and the minimal Ollama tool-calling exit ramp are not needed.

## Configuration used

- `~/.hermes/.env`
  - `API_SERVER_ENABLED=true`
  - `API_SERVER_KEY=<generated host secret>` (not recorded here)
- `~/.hermes/config.yaml`
  - `skills.external_dirs: [/home/ubuntu/tonina/skills/hermes]`
  - model: `provider: ollama-launch`, `base_url: http://127.0.0.1:11434/v1`,
    `default: glm-5.3-flash:cloud`
- Temporary stdio MCP smoke server registered as `phase0`
  (`/usr/bin/python3 /tmp/phase0-mcp/server.py`, one `ping_tool`). This is not the
  DNALinux MCP server — it exists only to verify Hermes's MCP plumbing.

## Results

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | API server liveness | **PASS** | `GET /health` → `{"status":"ok","platform":"hermes-agent","version":"1.0.3"}` |
| 2 | Capabilities | **PASS** | `/v1/capabilities`: chat completions, streaming, responses, runs + SSE events, stop/steer, approvals, tool-progress, sessions, session chat/stream/fork, reasoning streaming |
| 3 | Model discovery | **PASS** | `/v1/models` → `hermes-agent` (the stable Hermes alias) |
| 4 | Skills from `external_dirs` | **PASS** | `/v1/skills` → **77** skills, all `source=external`, `enabled`; includes `fastqc`, `fastp`, `spades`, `samtools`, `biopython`, `bwa-mem`, `seurat-*` |
| 5 | Non-streaming chat | **PASS** | `/v1/chat/completions` returned exactly `PHASE0-CHAT-OK` |
| 6 | Streaming chat (SSE) | **PASS** | 42 `chat.completion.chunk` frames, final text `PHASE0-STREAM-OK`, terminated by `[DONE]` |
| 7 | Session mapping / restore | **PASS** | `X-Hermes-Session-Id: phase0-session-1` recalled `ORCHID-77` on the next turn; the `phase0-restart` session still recalled its two marker lines **after a gateway restart** |
| 8 | Built-in tool calling through the Ollama-hosted model | **PASS** | `/v1/responses` output contained `function_call name=terminal` and the real output `PHASE0-TOOLCALL` |
| 9 | MCP tool calling through Hermes | **PASS** | `/v1/responses` called `tool_describe` → `tool_call` and returned `PHASE0-MCP-OK:hello` from the smoke server |
| 10 | Restart — graceful SIGTERM mid-tool | **PASS (honest)** | In-flight `sleep 30` finished inside the drain budget; the run completed truthfully. Marker contained exactly one `started`/`done` pair — **no duplicate execution**. Log: `Session phase0-restart paused: runtime_draining` |
| 11 | Restart — hard SIGKILL mid-tool | **PASS (honest)** | `GET /v1/runs/{id}` → **`status: "unknown"`** with `admission_id` + `execution_generation`; marker still one `started`, mtime unchanged — **no duplicate execution**. `POST …/resolve-unknown` → `outcome: "interrupted"`; the session then answered `PHASE0-RESOLVED-OK` |

Summary: **11/11 checks passed** (the initial script reported 8/9 only because it parsed
`/v1/skills` as a bare array; the endpoint returns `{"object":"list","data":[…]}`. The
corrected check is in `/tmp/phase0-mcp/phase0_checks.py`.)

## Integration facts the plan must respect

1. **MCP tools are mediated.** Hermes exposes an MCP server through the built-in
   `tool_describe` / `tool_call` tools. The model invokes `tool_call` with the inner
   DNALinux tool name and arguments. Plan cards must render the inner call, not the
   wrapper name. (Observed: `calls=['tool_describe','tool_call']`.)
2. **Crash recovery is explicit.** A hard gateway death leaves a run `unknown`
   (non-terminal, with `admission_id`/`execution_generation`). The session is paused until
   `resolve-unknown` is called; the settled outcome is `interrupted`. A graceful SIGTERM
   drains and may let an in-flight tool finish. An `unknown` turn is never success and is
   never evidence that a DNALinux container survived.
3. **API-server auth is a host secret.** Every request needs
   `Authorization: Bearer $API_SERVER_KEY`. Django must read it from the environment
   (not the DB, browser, logs, or container mounts).
4. **Skill identity is the frontmatter `name:`** (`bwa-mem`, `seurat-load-qc`), not the
   directory name (`bwamem`, `seurat_load_qc`). `external_dirs` points at
   `skills/hermes`, not the repository root.
5. **Do not infer Ollama model presence from `/v1/models`.** Phase 0's Ollama
   `/v1/models` listed only the locally pulled `deepseek-v4.1-flash:1017-cloud`, while
   the configured cloud model `glm-5.3-flash:cloud` was served correctly. Diagnostics
   should report the Hermes-configured provider/model and probe it directly;
   `ollama show <model>` reports the `tools` capability.
6. **Platform tool policy.** On the `api_server` platform Hermes blocked `execute_code`
   ("unattended platform") while `terminal` and MCP calls were allowed. DNALinux tools
   live behind the MCP server, so this does not block the design, but the enabled-tool
   policy must be verified again in Phase 4.
7. **Stale install marker.** `~/.hermes/.hermes-update-in-progress` remains from the
   killed installer (dead PID 7095). It did not block the retry or the gateway; Hermes's
   documented behavior is that a stale marker does not block the next update.

## Reproduce

```bash
# API server (foreground; or run as the systemd unit later)
hermes gateway run

# checks
/usr/bin/python3 -I -u /tmp/phase0-mcp/phase0_checks.py
```

## Follow-up for Phase 4 (not Phase 0)

- Re-run checks 8–9 against the **real DNALinux MCP server** and its actual tool schemas
  (`list_files`, `list_tools`, `get_tool`, `propose_analysis`, …).
- Remove or replace the temporary `phase0` MCP server entry
  (`hermes mcp remove phase0`) when the real server is wired.
- Install the gateway as a systemd unit and verify its restart/drain behavior under the
  service manager.
