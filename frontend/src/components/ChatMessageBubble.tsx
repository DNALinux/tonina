import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import { AlertTriangle, Copy, PlayCircle, RotateCcw } from "lucide-react";
import { Link } from "react-router-dom";
import type { ChatMessage } from "../lib/types";
import { formatDate } from "../lib/format";
import { statusLabel } from "../lib/phase3";
import { cn } from "../lib/cn";

interface ChatMessageBubbleProps {
  message: ChatMessage;
  isLastAssistant: boolean;
  streaming: boolean;
  onCopy: (content: string) => void;
  onRegenerate: () => void;
}

/** Stands in for the report of a run that Tonina sent to the assistant. */
function RunReportLine({ message }: { message: ChatMessage }) {
  const { run_id, goal, status } = message.metadata ?? {};
  return (
    <div className="flex items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
      <span className="h-px flex-1 bg-slate-200 dark:bg-slate-800" />
      <PlayCircle className="h-3.5 w-3.5 shrink-0" />
      <span className="min-w-0 truncate" title={goal}>
        Run {status ? statusLabel(status).toLowerCase() : "ended"}: {goal}
      </span>
      <Link
        to={`/runs?run=${run_id}`}
        className="shrink-0 font-medium text-emerald-600 underline dark:text-emerald-400"
      >
        View run
      </Link>
      <span className="h-px flex-1 bg-slate-200 dark:bg-slate-800" />
    </div>
  );
}

export function ChatMessageBubble({
  message,
  isLastAssistant,
  streaming,
  onCopy,
  onRegenerate,
}: ChatMessageBubbleProps) {
  const isUser = message.role === "user";
  const isStreaming = message.status === "streaming";

  if (message.role === "system") return <RunReportLine message={message} />;

  if (isUser) {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-emerald-600 px-4 py-2.5 text-sm text-white shadow-sm">
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex gap-3">
      <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-emerald-500/10 text-[10px] font-semibold text-emerald-600 dark:text-emerald-400">
        DNA
      </div>
      <div className="min-w-0 flex-1">
        <div
          className={cn(
            "rounded-xl border px-4 py-3",
            message.status === "failed"
              ? "border-red-200 bg-red-50/60 dark:border-red-950 dark:bg-red-950/20"
              : "border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900",
          )}
        >
          {message.content ? (
            <div className="chat-markdown text-slate-800 dark:text-slate-100">
              <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                rehypePlugins={[rehypeHighlight]}
              >
                {message.content}
              </ReactMarkdown>
              {isStreaming ? (
                <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse rounded-sm bg-emerald-500 align-middle" />
              ) : null}
            </div>
          ) : isStreaming ? (
            <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-500" />
              Thinking…
            </div>
          ) : message.status === "cancelled" ? (
            <p className="text-xs italic text-slate-400">
              Generation stopped before any response text was produced.
            </p>
          ) : (
            <p className="text-xs italic text-slate-400">Empty response.</p>
          )}

          {message.status === "cancelled" ? (
            <p className="mt-2 text-[11px] font-medium uppercase tracking-wide text-amber-600 dark:text-amber-400">
              stopped
            </p>
          ) : null}
          {message.status === "failed" ? (
            <div className="mt-2 flex items-start gap-1.5 text-[11px] text-red-600 dark:text-red-400">
              <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
              <span>{message.error || "The assistant failed to complete this turn."}</span>
            </div>
          ) : null}
        </div>

        <div className="mt-1 flex items-center gap-2 px-1 text-[10px] text-slate-400">
          <span>{message.model || "assistant"}</span>
          <span>·</span>
          <span>{formatDate(message.created_at)}</span>
          <button
            type="button"
            onClick={() => onCopy(message.content)}
            className="ml-auto inline-flex items-center gap-1 rounded px-1 py-0.5 hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-slate-800 dark:hover:text-slate-300"
            aria-label="Copy response"
          >
            <Copy className="h-3 w-3" /> Copy
          </button>
          {isLastAssistant && !streaming ? (
            <button
              type="button"
              onClick={onRegenerate}
              className="inline-flex items-center gap-1 rounded px-1 py-0.5 hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-slate-800 dark:hover:text-slate-300"
              aria-label="Regenerate response"
            >
              <RotateCcw className="h-3 w-3" /> Regenerate
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
