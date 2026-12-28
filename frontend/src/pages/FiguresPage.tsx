import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ExternalLink, FileImage } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import type { FigureRun, FigureWorkflow } from "../lib/types";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { formatBytes, formatDate } from "../lib/format";
import { Spinner } from "../components/ui/Spinner";
import { PageCloseLink } from "../components/PageCloseLink";

function statusLabel(status: string) {
  return status.replaceAll("_", " ");
}

function FigureStatusBadge({ status }: { status: string }) {
  const tone =
    status === "completed"
      ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
      : status === "failed"
        ? "bg-red-100 text-red-700 dark:bg-red-950/50 dark:text-red-300"
        : status === "queued" || status === "running"
          ? "bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300"
          : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300";
  return (
    <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide ${tone}`}>
      {statusLabel(status)}
    </span>
  );
}

function RunView({ run }: { run: FigureRun }) {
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

      {run.published_paths.length > 0 ? (
        <div className="rounded border border-emerald-200 bg-emerald-50/60 p-3 text-xs dark:border-emerald-900 dark:bg-emerald-950/20">
          <p className="font-semibold text-emerald-800 dark:text-emerald-300">
            Published to workspace
          </p>
          <ul className="mono mt-1 space-y-0.5 text-[10px] text-emerald-700 dark:text-emerald-300">
            {run.published_paths.map((path) => (
              <li key={path}>/workspace/{path}</li>
            ))}
          </ul>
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

function WorkflowDetail({ workflow }: { workflow: FigureWorkflow }) {
  const latestRun = workflow.runs[0] ?? null;
  const latestRevision = workflow.revisions[0] ?? null;

  return (
    <div className="space-y-4">
      <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-base font-semibold">{workflow.goal}</h2>
          <FigureStatusBadge status={workflow.status} />
        </div>
        <p className="mt-1 text-[11px] text-slate-500">
          Created {formatDate(workflow.created_at)} · {workflow.inputs.length} input(s)
          {latestRevision ? ` · revision ${latestRevision.number}` : ""}
        </p>
        {workflow.status === "queued" || workflow.status === "running" ? (
          <p className="mt-2 flex items-center gap-2 text-xs text-slate-500">
            <Spinner className="h-3 w-3" /> Rendering in the isolated sandbox. The
            figure will be published automatically when complete.
          </p>
        ) : null}
        {workflow.status === "completed" ? (
          <p className="mt-2 text-xs text-slate-500">
            Rendered and published automatically to the workspace.
          </p>
        ) : null}
        {workflow.status === "failed" ? (
          <p className="mt-2 text-xs text-slate-500">
            The render failed. Ask the assistant to revise the figure; a new validated
            submission renders and publishes automatically.
          </p>
        ) : null}
        {workflow.status === "draft" ? (
          <p className="mt-2 text-xs text-slate-500">
            The assistant is drafting. Once validated and submitted, the render runs
            and publishes automatically.
          </p>
        ) : null}
      </section>

      {latestRun ? <RunView run={latestRun} /> : null}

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
      return ["queued", "running"].includes(value.status) ? 1500 : 5000;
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

  return (
    <div className="mx-auto flex h-full w-full max-w-7xl flex-col gap-4 overflow-hidden p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2">
          <FileImage className="h-5 w-5 text-emerald-500" />
          <div>
            <h1 className="text-xl font-semibold tracking-tight">Authored figures</h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              BioFigure workflows render in an isolated sandbox and publish automatically.
            </p>
          </div>
        </div>
        <PageCloseLink label="Close figures" />
      </div>

      <div className="flex min-h-0 flex-1 gap-4 overflow-hidden">
      <aside className="w-80 shrink-0 overflow-y-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        {status.data && !status.data.enabled ? (
          <div className="border-b border-slate-200 p-3 dark:border-slate-800">
            <p className="text-[11px] text-amber-700 dark:text-amber-300">
              Disabled by the deployment. Enable authored figures to render generated code.
            </p>
          </div>
        ) : null}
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
            Ask the assistant in chat for a figure. It will draft, render, and publish
            it automatically.
          </p>
        ) : null}
      </aside>

      <main className="min-w-0 flex-1 overflow-y-auto">
        {detail.isPending && selectedId ? <Spinner /> : null}
        {detail.data ? (
          <WorkflowDetail workflow={detail.data} />
        ) : (
          <div className="rounded-lg border border-dashed border-slate-300 p-10 text-center text-sm text-slate-400 dark:border-slate-700">
            Select a figure workflow.
          </div>
        )}
      </main>
      </div>
    </div>
  );
}
