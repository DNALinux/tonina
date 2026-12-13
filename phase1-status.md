# Phase 1 — Foundation (status)

**Date:** 2026-12-13

## Implemented

**Backend**
- Django 5.2 + DRF project (`backend/`), environment-driven settings, OpenAPI
  (`/api/schema/`, `/api/docs/`).
- SQLite configured for WAL, `synchronous=NORMAL`, `busy_timeout=20000`,
  `transaction_mode=IMMEDIATE`, `foreign_keys=ON`. Verified live:
  `journal_mode=wal`.
- Session auth with CSRF (`/auth/csrf/`, `/auth/login/`, `/auth/logout/`,
  `/auth/me/`) and a normalized `{"error": {code, message}}` shape.
- **Workspace** model: UUID, owner, name, host directory name (never exposed),
  JSON settings (limits + agent instructions), default-workspace invariant.
  Creating a workspace creates `data/ references/ results/ scripts/ runs/`;
  deleting it removes the host directory safely.
- **WorkspaceFile** model: UUID `file_id`, normalized relative path unique per
  workspace, size, `present|missing` lifecycle, timestamps. Uploads and listings
  register rows; renames preserve `file_id`; deletions remove rows.
- **Path safety** (`services/paths.py`): rejects absolute paths, `..`, control
  characters, and symlink escapes; canonical `/workspace/...` display paths;
  host paths never returned.
- **Storage provider interface** (`services/storage.py`) with a local filesystem
  implementation (streamed writes, size limit, symlink-aware listing/search).
- File APIs: lazy directory listing, multi-file uploads (sequential per
  request; auto `" (1)"` duplicate suffix), mkdir, delete directory, rename,
  delete, bounded text preview (no biological previews), download, search.
- Sanitized diagnostics (`/system/status/`) and `/health`.

**Frontend**
- React 19 + TypeScript + Vite + Tailwind, TanStack Query, Zustand, Lucide.
- Session login, workspace selector/create, dark/light theme (dark default).
- Resizable/collapsible file explorer: lazy navigation, breadcrumbs, uploads
  with progress, drag-and-drop, new folder, context menu (preview, download,
  rename, copy canonical path, delete), search, missing-file badge.
- Settings shell: General (name/default/limits/agent instructions), Appearance,
  About & Diagnostics.
- Honest phase placeholders: no fake run or chat controls.

## Verification

- Backend: **34 pytest tests pass** (auth, isolation, path traversal, symlink
  escape, upload limits, duplicate naming, identity-preserving rename, external
  rename → missing + new identity, reconciliation/missing, preview bounds,
  download, cross-workspace IDs, diagnostics).
- Frontend: **4 Vitest tests pass**; `tsc -b && vite build` succeeds.
- Live smoke (real HTTP session, CSRF, cookies): login → create workspace →
  upload → list → preview → download → search → diagnostics all passed.
- Vite dev server + Django proxy: page title and `/health` proxy verified.
- SQLite live check: `journal_mode=wal`.

## Known limitations / follow-ups

- Chat, analysis plans, runs, tool catalog, and Podman execution are not present
  (Phases 2–4). The UI labels them as deferred.
- Upload progress is per-file; no resumable/multipart transfers and no upload
  cancellation yet, per the plan.
- The explorer has single selection, folder-first sorting, and Enter/double-click
  navigation. Multi-select and full keyboard tree navigation are follow-ups.
- Preview is generic text only; FASTQ and other biological formats are
  intentionally not previewed.
- Frontend primitives are hand-rolled Tailwind components; a fuller Shadcn/UI
  component set should be adopted with the Phase 2 chat UI.
- No Playwright E2E yet; the backend live smoke covers the API path.
- Deployment units and `install.sh` are Phase 5 (`deploy/README.md`).
- The dev database is not committed; create an admin user with
  `manage.py createsuperuser`.

## Next

Phase 2 — Web chat: wire the Phase 0-verified Hermes API server through a
Django `ChatService`, persist conversations/messages, stream tokens over
Channels, and show the read-only provider/model status. Phase 0 facts that apply:
bearer `API_SERVER_KEY`, `X-Hermes-Session-Id`, MCP `tool_describe`/`tool_call`
mediation, and `unknown` run recovery.
