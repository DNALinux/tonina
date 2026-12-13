import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronDown,
  MessageSquare,
  Pencil,
  Plus,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import type { Conversation } from "../lib/types";
import { errorMessage, formatDate } from "../lib/format";
import { useCurrentConversation } from "../hooks/useConversation";
import { cn } from "../lib/cn";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { Spinner } from "./ui/Spinner";
import { InputDialog } from "./InputDialog";
import { ConfirmDialog } from "./ConfirmDialog";

export function ConversationMenu({ workspaceId }: { workspaceId: string }) {
  const queryClient = useQueryClient();
  const { conversations, current, currentId, select } =
    useCurrentConversation(workspaceId);
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [renameTarget, setRenameTarget] = useState<Conversation | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Conversation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(search.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const searchResults = useQuery({
    queryKey: ["conversations", workspaceId, query],
    queryFn: () => api.listConversations(workspaceId, query),
    enabled: open && query.length > 0,
  });

  const items = query ? searchResults.data ?? [] : conversations;
  const loading = query ? searchResults.isPending : false;

  const create = useMutation({
    mutationFn: () => api.createConversation(workspaceId),
    onSuccess: async (conversation) => {
      await queryClient.invalidateQueries({
        queryKey: ["conversations", workspaceId],
      });
      select(conversation.id);
      setOpen(false);
      setSearch("");
      setQuery("");
      setError(null);
    },
    onError: (err) => setError(errorMessage(err)),
  });

  const rename = useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      api.updateConversation(workspaceId, id, title),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: ["conversations", workspaceId],
      });
      setRenameTarget(null);
      setError(null);
    },
    onError: (err) => setError(errorMessage(err)),
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.deleteConversation(workspaceId, id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: ["conversations", workspaceId],
      });
      if (deleteTarget && deleteTarget.id === currentId) select(null);
      setDeleteTarget(null);
      setError(null);
    },
    onError: (err) => setError(errorMessage(err)),
  });

  function handleSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setQuery(search.trim());
  }

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => {
          setError(null);
          setOpen((value) => !value);
        }}
        aria-label="Conversations"
        aria-haspopup="menu"
        aria-expanded={open}
        className="inline-flex h-9 max-w-[210px] items-center gap-2 rounded-md border border-slate-300 bg-white px-2.5 text-xs text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
      >
        <MessageSquare className="h-3.5 w-3.5 shrink-0 text-slate-400" />
        <span className="truncate">{current?.title || "New conversation"}</span>
        <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
      </button>

      {open ? (
        <div
          role="menu"
          className="absolute left-0 top-11 z-50 w-80 max-w-[calc(100vw-2rem)] overflow-hidden rounded-lg border border-slate-200 bg-white shadow-xl dark:border-slate-700 dark:bg-slate-900"
        >
          <div className="space-y-2 border-b border-slate-200 p-2 dark:border-slate-800">
            <form onSubmit={handleSearch} className="relative">
              <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <Input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search conversations"
                className="h-8 pl-7 text-xs"
                aria-label="Search conversations"
              />
              {search ? (
                <button
                  type="button"
                  onClick={() => {
                    setSearch("");
                    setQuery("");
                  }}
                  className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-0.5 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                  aria-label="Clear search"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              ) : null}
            </form>
            <Button
              size="sm"
              className="w-full justify-start"
              onClick={() => create.mutate()}
              disabled={create.isPending}
            >
              {create.isPending ? (
                <Spinner className="h-3.5 w-3.5" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              New conversation
            </Button>
            {error ? (
              <p className="rounded border border-red-200 bg-red-50 p-1.5 text-[11px] text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
                {error}
              </p>
            ) : null}
          </div>

          <div className="max-h-80 overflow-auto p-1">
            {loading ? (
              <div className="flex h-16 items-center justify-center">
                <Spinner />
              </div>
            ) : items.length === 0 ? (
              <p className="p-3 text-center text-[11px] text-slate-400">
                {query ? "No matching conversations." : "No conversations yet."}
              </p>
            ) : (
              items.map((conversation) => (
                <div
                  key={conversation.id}
                  className={cn(
                    "group flex items-center gap-1 rounded-md px-1.5 py-1.5",
                    currentId === conversation.id
                      ? "bg-emerald-500/10"
                      : "hover:bg-slate-100 dark:hover:bg-slate-800/70",
                  )}
                >
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      select(conversation.id);
                      setOpen(false);
                      setSearch("");
                      setQuery("");
                    }}
                    className="min-w-0 flex-1 text-left"
                  >
                    <span className="block truncate text-xs font-medium text-slate-700 dark:text-slate-200">
                      {conversation.title || "New conversation"}
                    </span>
                    <span className="block text-[10px] text-slate-400">
                      {conversation.message_count} message
                      {conversation.message_count === 1 ? "" : "s"} ·{" "}
                      {formatDate(conversation.updated_at)}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setOpen(false);
                      setRenameTarget(conversation);
                    }}
                    className="rounded p-0.5 text-slate-400 opacity-0 hover:bg-slate-200 group-hover:opacity-100 dark:hover:bg-slate-700"
                    aria-label={`Rename ${conversation.title || "conversation"}`}
                  >
                    <Pencil className="h-3 w-3" />
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setOpen(false);
                      setDeleteTarget(conversation);
                    }}
                    className="rounded p-0.5 text-slate-400 opacity-0 hover:bg-red-100 hover:text-red-600 group-hover:opacity-100 dark:hover:bg-red-950"
                    aria-label={`Delete ${conversation.title || "conversation"}`}
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>
              ))
            )}
          </div>
        </div>
      ) : null}

      <InputDialog
        open={Boolean(renameTarget)}
        title="Rename conversation"
        label="Title"
        initialValue={renameTarget?.title ?? ""}
        confirmLabel="Rename"
        busy={rename.isPending}
        error={error}
        onCancel={() => setRenameTarget(null)}
        onSubmit={(title) => {
          if (renameTarget) rename.mutate({ id: renameTarget.id, title });
        }}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete conversation"
        message={`Delete “${deleteTarget?.title || "New conversation"}” and all of its messages? This cannot be undone.`}
        confirmLabel="Delete"
        busy={remove.isPending}
        error={error}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (deleteTarget) remove.mutate(deleteTarget.id);
        }}
      />
    </div>
  );
}
