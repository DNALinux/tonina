import { useCallback, useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ListChecks,
  MessageSquare,
  Send,
  Square,
  Wifi,
  WifiOff,
} from "lucide-react";
import { api } from "../lib/api";
import type { ChatMessage } from "../lib/types";
import {
  applyDelta,
  dropTrailingAssistant,
  lastAssistantId,
  removeTemporary,
  upsertMessage,
} from "../lib/chat";
import { useChatSocket } from "../hooks/useChatSocket";
import type { ChatSocketEvent } from "../hooks/useChatSocket";
import {
  isRunActive,
  runStatusTone,
  statusLabel,
} from "../lib/phase3";
import { CatalogInUse } from "./CatalogInUse";
import { ChatMessageBubble } from "./ChatMessageBubble";
import { ExportMenu } from "./ExportMenu";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";

interface ChatPanelProps {
  workspaceId: string;
  conversationId: string | null;
  conversationTitle: string;
  onConversationsChanged: () => void;
}

export function ChatPanel({
  workspaceId,
  conversationId,
  conversationTitle,
  onConversationsChanged,
}: ChatPanelProps) {
  const queryClient = useQueryClient();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [toolNote, setToolNote] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const lastSentRef = useRef("");

  const inference = useQuery({
    queryKey: ["inference-status"],
    queryFn: api.inferenceStatus,
    refetchInterval: 60000,
  });

  const messagesQuery = useQuery({
    queryKey: ["messages", workspaceId, conversationId],
    queryFn: () => api.listMessages(workspaceId, conversationId!),
    enabled: Boolean(conversationId),
  });

  useEffect(() => {
    const loaded = messagesQuery.data ?? [];
    setMessages(loaded);
    const latest = loaded[loaded.length - 1];
    if (latest?.role === "assistant") {
      setStreaming(latest.status === "streaming");
    }
  }, [messagesQuery.data]);

  useEffect(() => {
    setInput("");
    setError(null);
    setNotice(null);
    setToolNote(null);
    setStreaming(false);
  }, [conversationId]);

  const handleEvent = useCallback(
    (event: ChatSocketEvent) => {
      switch (event.type) {
        case "socket.connected":
          onConversationsChanged();
          if (conversationId) {
            void queryClient.invalidateQueries({
              queryKey: ["messages", workspaceId, conversationId],
            });
          }
          break;
        case "socket.unauthorized":
          setError("Your session expired. Reload the page to sign in again.");
          break;
        case "socket.forbidden":
          setError("You do not have access to this conversation.");
          break;
        case "message.started": {
          const userMessage = event.user_message as ChatMessage | undefined;
          const assistantId = String(event.assistant_message_id ?? "");
          setMessages((previous) => {
            let next = removeTemporary(previous);
            if (event.regenerate) next = dropTrailingAssistant(next);
            if (userMessage) next = upsertMessage(next, userMessage);
            if (assistantId) {
              next = upsertMessage(next, {
                id: assistantId,
                role: "assistant",
                content: "",
                status: "streaming",
                created_at: new Date().toISOString(),
              });
            }
            return next;
          });
          setStreaming(true);
          setError(null);
          setToolNote(null);
          onConversationsChanged();
          break;
        }
        case "message.delta":
          setMessages((previous) =>
            applyDelta(
              previous,
              String(event.message_id ?? ""),
              String(event.delta ?? ""),
            ),
          );
          break;
        case "message.tool":
          setToolNote(
            `Assistant tool activity: ${String(event.tool ?? "tool")}${
              event.tool_status ? ` (${String(event.tool_status)})` : ""
            }`,
          );
          break;
        case "message.completed":
        case "message.stopped":
        case "message.failed": {
          const message = event.message as ChatMessage | undefined;
          if (message) {
            setMessages((previous) => upsertMessage(previous, message));
          }
          setStreaming(false);
          setToolNote(null);
          if (event.type === "message.failed") {
            setError(
              String(event.error ?? message?.error ?? "The assistant failed."),
            );
          }
          onConversationsChanged();
          if (conversationId) {
            void queryClient.invalidateQueries({
              queryKey: ["conversation-plans", workspaceId, conversationId],
            });
          }
          break;
        }
        case "error":
          if (event.code === "chat_busy") {
            // The assistant started to reply to a run at the same moment. The
            // message was not saved, so give the text back.
            setInput((current) => current || lastSentRef.current);
          }
          setError(String(event.message ?? "Chat error."));
          setStreaming(false);
          setToolNote(null);
          if (conversationId) {
            void queryClient.invalidateQueries({
              queryKey: ["messages", workspaceId, conversationId],
            });
          }
          break;
        default:
          break;
      }
    },
    [conversationId, workspaceId, queryClient, onConversationsChanged],
  );

  const { connected, reconnecting, send } = useChatSocket(
    conversationId,
    handleEvent,
  );

  const conversationPlans = useQuery({
    queryKey: ["conversation-plans", workspaceId, conversationId],
    queryFn: () => api.listPlans(workspaceId, conversationId!),
    enabled: Boolean(conversationId),
    refetchInterval: 3000,
  });

  useEffect(() => {
    if (!conversationId) return;
    void queryClient.invalidateQueries({
      queryKey: ["conversation-plans", workspaceId, conversationId],
    });
  }, [conversationId, workspaceId, queryClient, messages.length]);

  const ready = inference.data?.chat.ready ?? false;
  const provider = inference.data?.hermes.provider;
  const model = inference.data?.hermes.model;

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, streaming]);

  function sendMessage() {
    const content = input.trim();
    if (!content || !conversationId || streaming || !ready || !connected) return;

    const temporary: ChatMessage = {
      id: `temp-${Date.now()}`,
      role: "user",
      content,
      status: "complete",
      created_at: new Date().toISOString(),
    };
    setMessages((previous) => [...previous, temporary]);
    lastSentRef.current = content;
    setInput("");
    setError(null);
    setNotice(null);
    setToolNote(null);
    setStreaming(true);

    if (!send({ type: "message.send", content })) {
      setMessages((previous) =>
        previous.filter((message) => message.id !== temporary.id),
      );
      setStreaming(false);
      setError("Not connected to the chat service yet.");
    }
  }

  function regenerate() {
    if (!conversationId || streaming) return;
    lastSentRef.current = "";
    setStreaming(true);
    setError(null);
    setToolNote(null);
    if (!send({ type: "message.regenerate" })) {
      setStreaming(false);
      setError("Not connected to the chat service yet.");
    }
  }

  function stop() {
    if (streaming) send({ type: "message.stop" });
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendMessage();
    } else if (event.key === "Escape" && streaming) {
      event.preventDefault();
      stop();
    }
  }

  async function copy(content: string) {
    try {
      await navigator.clipboard.writeText(content);
      setNotice("Copied to clipboard.");
      window.setTimeout(() => setNotice(null), 2000);
    } catch {
      setNotice("Could not copy to the clipboard.");
    }
  }

  const lastAssistant = lastAssistantId(messages);
  const canSend =
    Boolean(conversationId) && ready && connected && !streaming && input.trim().length > 0;

  return (
    <div className="flex h-full min-w-0 flex-col">
      <div className="flex h-12 shrink-0 items-center gap-3 border-b border-slate-200 px-4 dark:border-slate-800">
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-sm font-semibold">
            {conversationTitle || "New conversation"}
          </h1>
          <div className="flex items-center gap-1.5 text-[10px] text-slate-400">
            {connected ? (
              <Wifi className="h-3 w-3 text-emerald-500" />
            ) : (
              <WifiOff className="h-3 w-3" />
            )}
            <span>
              {connected
                ? "connected"
                : reconnecting
                  ? "reconnecting…"
                  : "offline"}
            </span>
            {provider || model ? (
              <>
                <span>·</span>
                <span className="mono truncate">
                  {provider ?? "provider"} / {model ?? "model"}
                </span>
              </>
            ) : null}
            <CatalogInUse />
          </div>
        </div>
        <ExportMenu
          workspaceId={workspaceId}
          conversationId={conversationId}
          disabled={streaming}
        />
        <Link
          to="/overview"
          className="inline-flex h-8 items-center rounded-md px-2 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
        >
          Overview
        </Link>
      </div>

      {inference.isError ? (
        <div className="border-b border-red-200 bg-red-50 px-4 py-2 text-[11px] text-red-700 dark:border-red-950 dark:bg-red-950/30 dark:text-red-300">
          Cannot read inference status: {inference.error.message}
        </div>
      ) : !ready && !inference.isPending ? (
        <div className="flex items-start gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-[11px] text-amber-800 dark:border-amber-950 dark:bg-amber-950/30 dark:text-amber-300">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            Chat is unavailable: {inference.data?.chat.reason ?? "the assistant runtime is not ready."}{" "}
            Configure <code className="mono">HERMES_API_SERVER_KEY</code> on the server and
            make sure the Hermes gateway is running.
          </span>
        </div>
      ) : null}

      <div className="min-h-0 flex-1 overflow-auto p-4">
        {!conversationId ? (
          <div className="flex h-full items-center justify-center">
            <div className="max-w-md text-center">
              <MessageSquare className="mx-auto mb-3 h-8 w-8 text-slate-300 dark:text-slate-600" />
              <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-200">
                Select or create a conversation
              </h2>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                Use the conversation list to start a chat about this workspace.
              </p>
            </div>
          </div>
        ) : messagesQuery.isPending ? (
          <div className="flex h-full items-center justify-center">
            <Spinner />
          </div>
        ) : messagesQuery.isError ? (
          <p className="text-sm text-red-600 dark:text-red-400">
            {messagesQuery.error.message}
          </p>
        ) : messages.length === 0 ? (
          <div className="flex h-full items-center justify-center">
            <div className="max-w-md text-center">
              <MessageSquare className="mx-auto mb-3 h-8 w-8 text-emerald-500/70" />
              <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-200">
                Start a conversation
              </h2>
              <p className="mt-1 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                Ask about your project, discuss an analysis design, or request a
                summary. Execution and approved analysis plans arrive in Phase 3;
                for now this is a careful research assistant with no execution tools.
              </p>
            </div>
          </div>
        ) : (
          <div className="mx-auto max-w-3xl space-y-4">
            {messages.map((message) => (
              <ChatMessageBubble
                key={message.id}
                message={message}
                isLastAssistant={
                  message.role === "assistant" && message.id === lastAssistant
                }
                streaming={streaming}
                onCopy={(content) => void copy(content)}
                onRegenerate={regenerate}
              />
            ))}
            {(conversationPlans.data ?? []).length > 0 ? (
              <div className="space-y-2">
                <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  <ListChecks className="h-3.5 w-3.5" /> Analysis plans
                </p>
                {(conversationPlans.data ?? []).map((plan) => {
                  const run = plan.latest_run;
                  return (
                    <div
                      key={plan.id}
                      className="flex flex-wrap items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50/60 p-3 text-xs dark:border-emerald-900 dark:bg-emerald-950/20"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <p className="truncate font-medium text-slate-800 dark:text-slate-100">
                            {plan.goal || "Untitled plan"}
                          </p>
                          {run ? (
                            <>
                              {isRunActive(run.status) ? (
                                <Spinner className="h-3 w-3" />
                              ) : null}
                              <span
                                className={`rounded-full px-1.5 py-0.5 text-[9px] font-medium uppercase tracking-wide ${runStatusTone(
                                  run.status,
                                )}`}
                              >
                                {statusLabel(run.status)}
                              </span>
                            </>
                          ) : null}
                        </div>
                        <p className="text-[10px] text-slate-500 dark:text-slate-400">
                          {plan.steps.length} step
                          {plan.steps.length === 1 ? "" : "s"} ·{" "}
                          {plan.status === "proposed"
                            ? "awaiting your approval"
                            : run
                              ? `run ${run.steps_completed}/${run.step_count} steps completed`
                              : statusLabel(plan.status)}
                        </p>
                      </div>
                      {run ? (
                        <Link
                          to={`/runs?run=${run.id}`}
                          className="rounded-md bg-emerald-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-emerald-500"
                        >
                          View run
                        </Link>
                      ) : null}
                      <Link
                        to={`/plans?plan=${plan.id}`}
                        className={
                          run
                            ? "rounded-md border border-emerald-300 px-2.5 py-1 text-[11px] font-medium text-emerald-700 hover:bg-emerald-100 dark:border-emerald-800 dark:text-emerald-300 dark:hover:bg-emerald-950"
                            : "rounded-md bg-emerald-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-emerald-500"
                        }
                      >
                        Review plan
                      </Link>
                    </div>
                  );
                })}
              </div>
            ) : null}
            <div ref={bottomRef} />
          </div>
        )}
      </div>

      <div className="shrink-0 border-t border-slate-200 p-3 dark:border-slate-800">
        <div className="mx-auto max-w-3xl">
          {error ? (
            <div className="mb-2 flex items-start gap-2 rounded-md border border-red-200 bg-red-50 p-2 text-[11px] text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span className="flex-1">{error}</span>
              <button type="button" onClick={() => setError(null)} aria-label="Dismiss error">
                ×
              </button>
            </div>
          ) : null}
          {notice ? (
            <p className="mb-2 text-[11px] text-emerald-600 dark:text-emerald-400">
              {notice}
            </p>
          ) : null}
          {toolNote ? (
            <p className="mb-2 text-[11px] text-slate-500 dark:text-slate-400">
              {toolNote}
            </p>
          ) : null}

          <div className="rounded-lg border border-slate-300 bg-white focus-within:ring-2 focus-within:ring-emerald-500 dark:border-slate-700 dark:bg-slate-900">
            <textarea
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={handleKeyDown}
              rows={3}
              placeholder={
                conversationId
                  ? ready
                    ? "Message the assistant…"
                    : "Chat is unavailable until Hermes is configured."
                  : "Select a conversation to start."
              }
              disabled={!conversationId}
              className="w-full resize-none rounded-t-lg bg-transparent px-3 py-2 text-sm text-slate-900 outline-none placeholder:text-slate-400 disabled:cursor-not-allowed dark:text-slate-100"
            />
            <div className="flex items-center justify-between gap-2 px-2 pb-2">
              <span className="hidden text-[10px] text-slate-400 sm:inline">
                Enter to send · Shift+Enter for newline · Esc to stop
              </span>
              {streaming ? (
                <Button variant="secondary" size="sm" onClick={stop}>
                  <Square className="h-3.5 w-3.5" /> Stop
                </Button>
              ) : (
                <Button size="sm" onClick={sendMessage} disabled={!canSend}>
                  <Send className="h-3.5 w-3.5" /> Send
                </Button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
