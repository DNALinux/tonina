import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MessageSquare, Pencil, Plus, Search, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import type { Conversation } from "../lib/types";
import { errorMessage, formatDate } from "../lib/format";
import { cn } from "../lib/cn";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { Spinner } from "./ui/Spinner";
import { InputDialog } from "./InputDialog";
import { ConfirmDialog } from "./ConfirmDialog";

interface ConversationListProps {
  workspaceId: string;
  selectedId: string | null;
  onSelect: (conversationId: string | null) => void;
}

export function ConversationList({
  workspaceId,
  selectedId,
  onSelect,
}: ConversationListProps) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [renameTarget, setRenameTarget] = useState<Conversation | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Conversation | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(search.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    setSearch("");
    setQuery("");
  }, [workspaceId]);

  const conversations = useQuery({
    queryKey: ["conversations", workspaceId, query],
    queryFn: () => api.listConversations(workspaceId, query),
  });

  const create = useMutation({
    mutationFn: () => api.createConversation(workspaceId),
    onSuccess: async (conversation) => {
      await queryClient.invalidateQueries({ queryKey: ["conversations", workspaceId] });
      onSelect(conversation.id);
      setError(null);
    },
    onError: (err) => setError(errorMessage(err)),
  });

  async function submitRename(title: string) {
    if (!renameTarget) return;
    setBusy(true);
    setError(null);
    try {
      await api.updateConversation(workspaceId, renameTarget.id, title);
      await queryClient.invalidateQueries({ queryKey: ["conversations", workspaceId] });
      setRenameTarget(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function submitDelete() {
    if (!deleteTarget) return;
    setBusy(true);
    setError(null);
    try {
      await api.deleteConversation(workspaceId, deleteTarget.id);
      await queryClient.invalidateQueries({ queryKey: ["conversations", workspaceId] });
      if (selectedId === deleteTarget.id) onSelect(null);
      setDeleteTarget(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex h-full w-64 shrink-0 flex-col border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
      <div className="border-b border-slate-200 p-3 dark:border-slate-800">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Conversations
          </h2>
          <Button
            size="icon"
            variant="ghost"
            className="h-7 w-7"
            onClick={() => create.mutate()}
            disabled={create.isPending}
            aria-label="New conversation"
            title="New conversation"
          >
            {create.isPending ? <Spinner className="h-3.5 w-3.5" /> : <Plus className="h-4 w-4" />}
          </Button>
        </div>
        <div className="relative">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <Input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search conversations"
            className="h-8 pl-7 text-xs"
            aria-label="Search conversations"
          />
        </div>
      </div>

      {error ? (
        <p className="mx-3 mt-2 rounded border border-red-200 bg-red-50 p-2 text-[11px] text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          {error}
        </p>
      ) : null}

      <div className="min-h-0 flex-1 overflow-auto p-1.5">
        {conversations.isPending ? (
          <div className="flex h-20 items-center justify-center">
            <Spinner />
          </div>
        ) : conversations.isError ? (
          <p className="p-2 text-xs text-red-600 dark:text-red-400">
            {conversations.error.message}
          </p>
        ) : (conversations.data ?? []).length === 0 ? (
          <p className="p-3 text-center text-[11px] text-slate-400">
            {query ? "No matching conversations." : "No conversations yet."}
          </p>
        ) : (
          (conversations.data ?? []).map((conversation) => (
            <div
              key={conversation.id}
              className={cn(
                "group flex items-start gap-1 rounded-md px-2 py-2",
                selectedId === conversation.id
                  ? "bg-emerald-500/10"
                  : "hover:bg-slate-100 dark:hover:bg-slate-800/70",
              )}
            >
              <button
                type="button"
                onClick={() => onSelect(conversation.id)}
                className="min-w-0 flex-1 text-left"
              >
                <div className="flex items-center gap-1.5">
                  <MessageSquare className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                  <span className="truncate text-xs font-medium text-slate-700 dark:text-slate-200">
                    {conversation.title || "New conversation"}
                  </span>
                </div>
                <div className="mt-0.5 pl-5 text-[10px] text-slate-400">
                  {conversation.message_count} message
                  {conversation.message_count === 1 ? "" : "s"} ·{" "}
                  {formatDate(conversation.updated_at)}
                </div>
              </button>
              <div className="flex shrink-0 flex-col gap-0.5 opacity-0 group-hover:opacity-100">
                <button
                  type="button"
                  onClick={() => setRenameTarget(conversation)}
                  className="rounded p-0.5 text-slate-400 hover:bg-slate-200 dark:hover:bg-slate-700"
                  aria-label={`Rename ${conversation.title || "conversation"}`}
                >
                  <Pencil className="h-3 w-3" />
                </button>
                <button
                  type="button"
                  onClick={() => setDeleteTarget(conversation)}
                  className="rounded p-0.5 text-slate-400 hover:bg-red-100 hover:text-red-600 dark:hover:bg-red-950"
                  aria-label={`Delete ${conversation.title || "conversation"}`}
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </div>
            </div>
          ))
        )}
      </div>

      <InputDialog
        open={Boolean(renameTarget)}
        title="Rename conversation"
        label="Title"
        initialValue={renameTarget?.title ?? ""}
        confirmLabel="Rename"
        busy={busy}
        error={error}
        onCancel={() => setRenameTarget(null)}
        onSubmit={(title) => void submitRename(title)}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete conversation"
        message={`Delete “${deleteTarget?.title || "New conversation"}” and all of its messages? This cannot be undone.`}
        confirmLabel="Delete"
        busy={busy}
        error={error}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void submitDelete()}
      />
    </div>
  );
}
