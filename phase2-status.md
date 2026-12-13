# Phase 2 — Web Chat (status)

**Date:** 2026-12-13

## Implemented

**Backend**
- **Conversation** (workspace-scoped, title, stable Hermes session id) and
  **Message** (user/assistant, `streaming|complete|failed|cancelled`, model,
  usage, error) models; **AgentRun** records each turn's Hermes session, model,
  status, usage, Tonina revision, and prompt revision.
- **ChatService** (`apps/chat/services.py`): short DB transactions around the
  turn, bounded history (last 40 complete messages), a system prompt with
  scientific-restraint rules plus workspace instructions, streaming from Hermes,
  and honest finalization on complete / failure / cancellation.
- **Hermes adapter** (`apps/agent/hermes.py`): bearer-authenticated
  `/v1/chat/completions` SSE streaming with `X-Hermes-Session-Id`; normalized
  `delta` / `tool` / `usage` events; sanitized errors. The key is never exposed.
- **WebSocket** `/ws/chat/{conversation_id}/` (Channels + Daphne):
  `message.send`, `message.stop`, `message.regenerate`, `ping`; server events
  `message.started`, `message.delta`, `message.completed`, `message.stopped`,
  `message.failed`, `message.tool`, `error`. Session-authenticated and
  workspace-authorized; one active turn per conversation (stale runs fail after
  10 minutes).
- **REST**: conversation list/create/rename/delete/search (title + message
  content), message history, a synchronous send fallback, regenerate, and
  `/api/v1/inference/status/` (Hermes version/provider/model, Ollama
  reachability/version/model kind/tool capability, chat readiness). No secrets.
- **Tool posture:** Hermes's `api_server` platform is restricted to
  `no_mcp` with all built-in toolsets disabled. Phase 2 chat has **no execution
  tools**, so it cannot run a shell, Podman, web, or file operations. Skills
  remain available via `external_dirs` for guidance.

**Frontend**
- Main view is now the chat: conversation dropdown in the top header (new, search, rename, delete; remembered per workspace),
  streaming message panel, Markdown + GFM + syntax highlighting, copy,
  regenerate, stop, auto-scroll, reconnect with backoff.
- Composer: Enter sends, Shift+Enter newline, Esc stops; read-only
  provider/model badge; honest unavailable state when Hermes is not configured;
  live connection indicator.
- Workspace overview retained at `/overview`; settings and diagnostics updated
  with an Assistant runtime panel (Hermes/Ollama/model kind/tool calling/ready).
- Vite proxies `/api`, `/health`, and `/ws` to Django; the WebSocket origin
  validator accepts configured SPA origins, including the dev port.

## Verification

- **Backend: 49 pytest tests pass**, including:
  - conversation CRUD, search, isolation, history, busy-turn refusal,
    regenerate, input limits
  - ChatService completion, upstream failure, and cancellation finalization
  - WebSocket authenticated streaming and anonymous rejection
  - inference status shape and no-secret assertion
- **Frontend: 11 Vitest tests pass**, including Markdown/code rendering and chat
  message helpers; `tsc -b && vite build` succeeds.
- **Live checks:**
  - ChatService → Hermes returned `PHASE2-CHAT-OK` with a completed AgentRun and
    Hermes session id.
  - Through the Vite proxy: login → workspace → conversation → REST turn →
    `PHASE2-WEB-OK`, correct provider/model/Ollama status.
  - Through the Vite proxy: WebSocket streaming → `PHASE2-WS-OK`, with deltas and
    a persisted completed assistant message.
- SQLite remains WAL; the Hermes gateway is a systemd user service.

## Known limitations / follow-ups

- Analysis plans, tool proposals, execution, validation, and provenance are
  Phase 3/4. The chat says so and has no execution tools.
- The REST send endpoint is a fallback and blocks a web worker while streaming;
  the UI uses the WebSocket.
- History sent to the model is capped at 40 messages; no context compaction yet.
- Tool progress events are surfaced as a status line; structured tool cards
  arrive with the DNALinux MCP tool surface in Phase 4.
- No Playwright E2E yet; channel-level WebSocket tests and live proxy checks
  cover the transport.
- The production bundle is ~736 KB (markdown/highlighting); code-splitting is a
  polish item.
- `platform_toolsets.api_server` was changed on the host to enforce the
  tool-free posture; the deployment script must apply the same setting and
  Phase 4 must replace `no_mcp` with an explicit MCP-only list.
