import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, ExternalLink, FileImage, X } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import type { FigureRun, FigureWorkflow } from "../lib/types";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { formatBytes, formatDate } from "../lib/format";
import { Button } from "../components/ui/Button";
import { Spinner } from "../components/ui/Spinner";

function statusLabel(status: string) {
  return status.replaceAll("_", " ");
}

function FigureStatusBadge({ status }: { status: string }) {
  const tone =
    status === "accepted"
      ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
      : status === "failed"
        ? "bg-red-100 text-red-700 dark:bg-red-950/50 dark:text-red-300"
        : status === "review_required" || status === "awaiting_approval"
          ? "bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300"
          : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300";
  return (
    <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide ${tone}`}>
      {statusLabel(status)}
    </span>
  );
}

function CodeBlock({ content }: { content: string }) {
  return (
    <pre className="mono max-h-96 overflow-auto whitespace-pre-wrap break-words rounded border border-slate-200 bg-slate-50 p-2 text-[11px] text-slate-700 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-200">
      {content}
    </pre>
  );
}

function RunView({
  run,
  onReview,
  reviewPending,
}: {
  run: FigureRun;
  onReview: (verdict: "accepted" | "changes_requested", notes: string) => void;
  reviewPending: boolean;
}) {
  const [notes, setNotes] = useState("");
  const figures = run.artifacts.filter((item) => item.format === "png" || item.format === "pdf");
  return (
    <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold">Render {run.id.slice(0, 8)}</h3>
        <FigureStatusBadge status={run.status} />
        {run.exit_code !== null ? (
          <span className="mono text-[10px] text-slate-400">exit {run.exit_code}</span>
        ) : null}
      </div>
      {run.error ? (
        <div className="flex items-start gap-1.5 rounded border border-red-200 bg-red-50 p-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{run.error}</span>
        </div>
      ) : null}
      {figures.length > 0 ? (
        <div className="space-y-3">
          {figures.map((artifact) => (
            <div key={artifact.path}>
              {artifact.format === "png" ? (
                <a href={artifact.file_url} target="_blank" rel="noreferrer" title="Open at full size">
                  <img
                    src={artifact.file_url}
                    alt={artifact.path}
                    className="max-h-[70vh] max-w-full rounded border border-slate-200 bg-white object-contain dark:border-slate-700"
                  />
                </a>
              ) : (
                <a
                  href={artifact.file_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-xs text-sky-600 hover:underline dark:text-sky-400"
                >
                  <ExternalLink className="h-3.5 w-3.5" /> Open {artifact.path}
                </a>
              )}
              <p className="mt-1 text-[10px] text-slate-400">
                {artifact.path} · {formatBytes(artifact.size_bytes)}
              </p>
            </div>
          ))}
        </div>
      ) : null}

      {run.status === "review_required" && !run.review ? (
        <div className="rounded border border-amber-200 bg-amber-50 p-3 dark:border-amber-900 dark:bg-amber-950/30">
          <p className="text-xs font-semibold text-amber-900 dark:text-amber-200">
            Pending visual review
          </p>
          <p className="mt-1 text-[11px] text-amber-800 dark:text-amber-300">
            Open the current figure at full size. Accepting publishes it to the workspace.
            Automated receipts from generated code are not a visual check.
          </p>
          <textarea
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
            rows={2}
            placeholder="Review notes (required when requesting changes)"
            className="mt-2 w-full rounded border border-amber-300 bg-white p-2 text-xs dark:border-amber-900 dark:bg-slate-950"
          />
          <div className="mt-2 flex flex-wrap gap-2">
            <Button
              size="sm"
              onClick={() => onReview("accepted", notes)}
              disabled={reviewPending}
            >
              <Check className="h-3.5 w-3.5" /> Accept and publish
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => onReview("changes_requested", notes)}
              disabled={reviewPending || !notes.trim()}
            >
              <X className="h-3.5 w-3.5" /> Request changes
            </Button>
          </div>
        </div>
      ) : null}

      {run.review ? (
        <div className="rounded border border-slate-200 p-3 text-xs dark:border-slate-800">
          <p className="font-semibold">
            {run.review.verdict === "accepted" ? "Accepted" : "Changes requested"}
          </p>
          {run.review.notes ? <p className="mt-1 text-slate-500">{run.review.notes}</p> : null}
          {run.review.published_paths.length > 0 ? (
            <ul className="mono mt-2 space-y-0.5 text-[10px] text-slate-500">
              {run.review.published_paths.map((path) => (
                <li key={path}>/workspace/{path}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      {run.logs ? (
        <details>
          <summary className="cursor-pointer text-[11px] font-semibold text-slate-500">
            Render log (generated code output)
          </summary>
          <pre className="mono mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded bg-slate-950 p-2 text-[10px] text-slate-200">
            {run.logs}
          </pre>
        </details>
      ) : null}
    </section>
  );
}

function WorkflowDetail({
  workflow,
  onInvalidate,
}: {
  workflow: FigureWorkflow;
  onInvalidate: () => Promise<void>;
}) {
  const [error, setError] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const proposed = workflow.revisions.find((item) => item.status === "proposed") ?? null;
  const latestRun = workflow.runs[0] ?? null;

  const approve = useMutation({
    mutationFn: (revisionId: string) => api.approveFigureRevision(revisionId),
    onSuccess: async () => {
      setError(null);
      await onInvalidate();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Approval failed."),
  });
  const reject = useMutation({
    mutationFn: (revisionId: string) => api.rejectFigureRevision(revisionId, rejectReason),
    onSuccess: async () => {
      setRejectReason("");
      setError(null);
      await onInvalidate();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Rejection failed."),
  });
  const review = useMutation({
    mutationFn: ({ runId, verdict, notes }: { runId: string; verdict: "accepted" | "changes_requested"; notes: string }) =>
      api.reviewFigureRun(runId, verdict, notes),
    onSuccess: async () => {
      setError(null);
      await onInvalidate();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Review failed."),
  });

  return (
    <div className="space-y-4">
      <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-base font-semibold">{workflow.goal}</h2>
          <FigureStatusBadge status={workflow.status} />
        </div>
        <p className="mt-1 text-[11px] text-slate-500">
          Created {formatDate(workflow.created_at)} · {workflow.inputs.length} input(s)
        </p>
        {error ? (
          <p className="mt-2 rounded border border-red-200 bg-red-50 p-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
            {error}
          </p>
        ) : null}
        {workflow.status === "changes_requested" ? (
          <p className="mt-2 text-xs text-slate-500">
            Ask the assistant to revise the draft. A new revision must be validated and approved.
          </p>
        ) : null}
        {workflow.status === "draft" ? (
          <p className="mt-2 text-xs text-slate-500">
            The assistant is drafting. Nothing can run until it validates, submits, and you approve.
          </p>
        ) : null}
      </section>

      {proposed && proposed.files ? (
        <section className="space-y-3 rounded-lg border border-amber-300 bg-amber-50/60 p-4 dark:border-amber-900 dark:bg-amber-950/20">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold">Review code revision {proposed.number}</h3>
            <FigureStatusBadge status="awaiting approval" />
          </div>
          <p className="text-xs text-amber-900 dark:text-amber-200">
            <strong>Generated code, not reviewed by Tonina.</strong> Approval runs this exact snapshot
            in an isolated sandbox with read-only inputs and no workspace access. You will still need
            to inspect the rendered image before it is published.
          </p>
          <div className="text-[11px] text-slate-600 dark:text-slate-300">
            Entrypoint: <span className="mono">{proposed.entrypoint}</span> ·{" "}
            {proposed.inputs.length} attached input(s) · image{" "}
            <span className="mono">{proposed.image.slice(0, 45)}…</span>
          </div>
          <details open>
            <summary className="cursor-pointer text-xs font-semibold">
              Data and Design Spec
            </summary>
            <div className="mt-2 space-y-2">
              {proposed.inputs.map((item) => (
                <p key={item.path} className="mono text-[10px]">
                  {item.role}: {item.path} ({item.sha256.slice(0, 12)}…)
                </p>
              ))}
            </div>
          </details>
          {proposed.files.map((file) => (
            <details key={file.path} open={file.path === proposed.entrypoint}>
              <summary className="cursor-pointer text-xs font-semibold">
                {file.path} ({formatBytes(file.size_bytes)})
              </summary>
              <div className="mt-2">
                <CodeBlock content={file.content} />
              </div>
            </details>
          ))}
          <div className="flex flex-wrap items-center gap-2">
            <Button
              onClick={() => approve.mutate(proposed.id)}
              disabled={approve.isPending}
            >
              <Check className="h-4 w-4" /> Approve exact code and queue render
            </Button>
            <input
              value={rejectReason}
              onChange={(event) => setRejectReason(event.target.value)}
              placeholder="Reason for requesting changes"
              className="min-w-56 flex-1 rounded border border-slate-300 bg-white px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
            />
            <Button
              variant="ghost"
              onClick={() => reject.mutate(proposed.id)}
              disabled={reject.isPending || !rejectReason.trim()}
            >
              Request changes
            </Button>
          </div>
        </section>
      ) : null}

      {latestRun ? (
        <RunView
          run={latestRun}
          onReview={(verdict, notes) =>
            review.mutate({ runId: latestRun.id, verdict, notes })
          }
          reviewPending={review.isPending}
        />
      ) : null}

      <details className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-slate-500">
          Trusted validation
        </summary>
        <pre className="mono mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded bg-slate-950 p-2 text-[10px] text-slate-200">
          {JSON.stringify(workflow.last_validation, null, 2)}
        </pre>
      </details>
    </div>
  );
}

export function FiguresPage() {
  const { current } = useCurrentWorkspace();
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const requestedWorkflow = searchParams.get("workflow");
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const status = useQuery({ queryKey: ["figures-status"], queryFn: api.figureStatus });
  const workflows = useQuery({
    queryKey: ["figures", current?.id],
    queryFn: () => api.listFigureWorkflows(current!.id),
    enabled: Boolean(current),
    refetchInterval: 3000,
  });
  const detail = useQuery({
    queryKey: ["figure", selectedId],
    queryFn: () => api.getFigureWorkflow(selectedId!),
    enabled: Boolean(selectedId),
    refetchInterval: (query) => {
      const value = query.state.data;
      if (!value) return 3000;
      return ["approved", "running"].includes(value.status) ? 1500 : 5000;
    },
  });

  useEffect(() => {
    setSelectedId(null);
  }, [current?.id]);
  useEffect(() => {
    const items = workflows.data ?? [];
    if (items.length === 0) {
      setSelectedId(null);
      return;
    }
    if (
      requestedWorkflow &&
      items.some((item) => item.id === requestedWorkflow) &&
      (!selectedId || selectedId === items[0]?.id)
    ) {
      setSelectedId(requestedWorkflow);
      return;
    }
    if (!selectedId || !items.some((item) => item.id === selectedId)) {
      setSelectedId(items[0].id);
    }
  }, [workflows.data, selectedId, requestedWorkflow]);

  async function invalidate() {
    await queryClient.invalidateQueries({ queryKey: ["figures", current?.id] });
    if (selectedId) {
      await queryClient.invalidateQueries({ queryKey: ["figure", selectedId] });
    }
  }

  return (
    <div className="mx-auto flex h-full w-full max-w-7xl gap-4 overflow-hidden p-4">
      <aside className="w-80 shrink-0 overflow-y-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <div className="border-b border-slate-200 p-3 dark:border-slate-800">
          <h1 className="flex items-center gap-2 text-sm font-semibold">
            <FileImage className="h-4 w-4" /> Authored figures
          </h1>
          {status.data && !status.data.enabled ? (
            <p className="mt-2 text-[11px] text-amber-700 dark:text-amber-300">
              Disabled by the deployment. Enable authored figures to run approved generated code.
            </p>
          ) : null}
        </div>
        {workflows.isPending && current ? <div className="p-3"><Spinner /></div> : null}
        <ul className="divide-y divide-slate-200 dark:divide-slate-800">
          {(workflows.data ?? []).map((item) => (
            <li key={item.id}>
              <button
                type="button"
                onClick={() => setSelectedId(item.id)}
                className={`w-full p-3 text-left ${
                  selectedId === item.id
                    ? "bg-slate-100 dark:bg-slate-800"
                    : "hover:bg-slate-50 dark:hover:bg-slate-800/50"
                }`}
              >
                <span className="line-clamp-2 text-xs font-medium">{item.goal}</span>
                <span className="mt-1 flex items-center gap-1.5">
                  <FigureStatusBadge status={item.status} />
                  <span className="text-[10px] text-slate-400">
                    {formatDate(item.updated_at)}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
        {current && (workflows.data ?? []).length === 0 && !workflows.isPending ? (
          <p className="p-3 text-xs text-slate-400">
            Ask the assistant in chat for a figure. It will create a draft here for code approval.
          </p>
        ) : null}
      </aside>

      <main className="min-w-0 flex-1 overflow-y-auto">
        {detail.isPending && selectedId ? <Spinner /> : null}
        {detail.data ? (
          <WorkflowDetail workflow={detail.data} onInvalidate={invalidate} />
        ) : (
          <div className="rounded-lg border border-dashed border-slate-300 p-10 text-center text-sm text-slate-400 dark:border-slate-700">
            Select a figure workflow.
          </div>
        )}
      </main>
    </div>
  );
}
