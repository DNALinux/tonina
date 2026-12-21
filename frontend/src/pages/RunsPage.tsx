import { useCallback, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Download,
  Image as ImageIcon,
  PlayCircle,
  Square,
  ZoomIn,
} from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import type { RunArtifact, RunStep } from "../lib/types";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { useRunSocket } from "../hooks/useRunSocket";
import type { ChatSocketEvent } from "../hooks/useChatSocket";
import {
  canonicalPath,
  formatCommand,
  isImageArtifact,
  isRunActive,
  runStatusTone,
  statusLabel,
  validationSummary,
} from "../lib/phase3";
import { formatBytes, formatDate } from "../lib/format";
import { ImagePreviewDialog } from "../components/ImagePreviewDialog";
import { PageCloseLink } from "../components/PageCloseLink";
import { Button } from "../components/ui/Button";
import { Spinner } from "../components/ui/Spinner";

function StatusBadge({ status }: { status: string }) {
  return (
    <span
      className={`rounded-full px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide ${runStatusTone(status)}`}
    >
      {statusLabel(status)}
    </span>
  );
}

function StepCard({ step, liveLog }: { step: RunStep; liveLog: string }) {
  const logText = liveLog || step.log_tail || "";
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold">
          {step.index + 1}. {step.tool_display}
        </span>
        <StatusBadge status={step.status} />
        {step.exit_code !== null ? (
          <span className="mono text-[10px] text-slate-400">exit {step.exit_code}</span>
        ) : null}
        <span className="ml-auto text-[10px] text-slate-400">
          {validationSummary(step)}
        </span>
      </div>
      <p className="mono mt-1 text-[10px] text-slate-400">
        {step.step_key} · {step.image_tag} · {step.image_digest.slice(0, 23)}…
      </p>
      {step.command?.length ? (
        <div className="mt-2">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Command
          </p>
          <pre className="mono mt-1 overflow-x-auto whitespace-pre-wrap break-words rounded border border-slate-200 bg-slate-50 p-2 text-[10px] text-slate-700 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-200">
            {formatCommand(step.command)}
          </pre>
        </div>
      ) : null}
      {step.error ? (
        <div className="mt-2 flex items-start gap-1.5 rounded border border-red-200 bg-red-50 p-2 text-[11px] text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
          <span>
            {step.failure_stage ? `${step.failure_stage}: ` : ""}
            {step.error}
          </span>
        </div>
      ) : null}
      <details className="mt-2" open={isRunActive(step.status)}>
        <summary className="cursor-pointer text-[10px] font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">
          Logs
        </summary>
        <pre className="mono mt-1 max-h-56 overflow-auto whitespace-pre-wrap break-words rounded bg-slate-950 p-2 text-[10px] text-slate-200">
          {logText || "No logs yet."}
        </pre>
      </details>
    </section>
  );
}

function ArtifactThumbnail({
  workspaceId,
  artifact,
  onOpen,
}: {
  workspaceId: string;
  artifact: RunArtifact;
  onOpen: () => void;
}) {
  const [failed, setFailed] = useState(false);
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={`Open image preview for ${canonicalPath(artifact.path)}`}
      title="Open image preview"
      className="group relative block h-16 w-16 shrink-0 overflow-hidden rounded-md border border-slate-200 bg-white dark:border-slate-700"
    >
      {failed ? (
        <span className="flex h-full w-full items-center justify-center text-slate-400">
          <ImageIcon className="h-5 w-5" />
        </span>
      ) : (
        <img
          src={api.imagePreviewUrl(workspaceId, artifact.file_id)}
          alt=""
          loading="lazy"
          onError={() => setFailed(true)}
          className="h-full w-full object-cover"
        />
      )}
      <span className="absolute inset-0 flex items-center justify-center bg-slate-950/0 opacity-0 transition group-hover:bg-slate-950/35 group-hover:opacity-100">
        <ZoomIn className="h-5 w-5 text-white drop-shadow" />
      </span>
      <span className="absolute bottom-1 right-1 rounded bg-slate-950/70 p-0.5 text-white shadow">
        <ZoomIn className="h-3 w-3" />
      </span>
    </button>
  );
}

export function RunsPage() {
  const queryClient = useQueryClient();
  const { current } = useCurrentWorkspace();
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedRun = searchParams.get("run");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [liveLogs, setLiveLogs] = useState<Record<string, string>>({});
  const [imagePreview, setImagePreview] = useState<RunArtifact | null>(null);

  const runs = useQuery({
    queryKey: ["runs", current?.id],
    queryFn: () => api.listRuns(current!.id),
    enabled: Boolean(current),
    refetchInterval: 2000,
  });

  useEffect(() => {
    setSelectedId(null);
    setLiveLogs({});
  }, [current?.id]);

  useEffect(() => {
    const items = runs.data ?? [];
    if (items.length === 0) {
      if (selectedId !== null) setSelectedId(null);
      return;
    }
    if (selectedId && items.some((run) => run.id === selectedId)) return;
    if (requestedRun && items.some((run) => run.id === requestedRun)) {
      setSelectedId(requestedRun);
      return;
    }
    setSelectedId(items[0].id);
  }, [runs.data, selectedId, requestedRun]);

  const selected = (runs.data ?? []).find((run) => run.id === selectedId) ?? null;
  const runDetail = useQuery({
    queryKey: ["run", current?.id, selectedId],
    queryFn: () => api.getRun(selectedId!),
    enabled: Boolean(selectedId),
    refetchInterval: isRunActive(selected?.status ?? "") ? 1000 : 5000,
  });
  const artifacts = useQuery({
    queryKey: ["run-artifacts", current?.id, selectedId],
    queryFn: () => api.runArtifacts(selectedId!),
    enabled: Boolean(selectedId),
    refetchInterval: isRunActive(selected?.status ?? "") ? 2000 : false,
  });

  const invalidateRun = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["runs", current?.id] });
    if (selectedId) {
      void queryClient.invalidateQueries({
        queryKey: ["run", current?.id, selectedId],
      });
      void queryClient.invalidateQueries({
        queryKey: ["run-artifacts", current?.id, selectedId],
      });
    }
  }, [queryClient, current?.id, selectedId]);

  const handleEvent = useCallback(
    (event: ChatSocketEvent) => {
      const payload = (event.payload ?? {}) as Record<string, unknown>;
      switch (event.type) {
        case "socket.connected":
          setLiveLogs({});
          invalidateRun();
          break;
        case "run.log": {
          const stepId = String(payload.step_id ?? "");
          const chunk = String(payload.chunk ?? "");
          if (stepId && chunk) {
            setLiveLogs((previous) => ({
              ...previous,
              [stepId]: `${previous[stepId] ?? ""}${chunk}\n`,
            }));
          }
          break;
        }
        case "run.started":
        case "run.step.started":
        case "run.step.validating":
        case "run.step.completed":
        case "run.step.failed":
        case "run.step.cancelled":
        case "run.completed":
        case "run.failed":
        case "run.cancelled":
        case "run.interrupted":
        case "artifact.created":
          invalidateRun();
          break;
        default:
          break;
      }
    },
    [invalidateRun],
  );

  const { connected, reconnecting } = useRunSocket(
    current?.id ?? null,
    handleEvent,
  );

  const cancel = useMutation({
    mutationFn: () => api.cancelRun(selectedId!),
    onSuccess: invalidateRun,
  });

  if (!current) {
    return (
      <div className="p-6 text-sm text-slate-500 dark:text-slate-400">
        Create a workspace first; runs are workspace-scoped.
      </div>
    );
  }

  const run = runDetail.data ?? selected;

  return (
    <div className="mx-auto max-w-6xl p-6">
      <div className="mb-5 flex items-start justify-between gap-3">
        <div className="flex items-center gap-2">
          <PlayCircle className="h-5 w-5 text-emerald-500" />
          <div>
            <h1 className="text-xl font-semibold tracking-tight">Runs</h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Runtime Service state, logs, validation, and artifacts.{" "}
              <span className={connected ? "text-emerald-500" : "text-slate-400"}>
                {connected ? "live" : reconnecting ? "reconnecting…" : "offline"}
              </span>
            </p>
          </div>
        </div>
        <PageCloseLink label="Close runs" />
      </div>

      <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
        <aside>
          {runs.isPending ? (
            <div className="flex h-20 items-center justify-center">
              <Spinner />
            </div>
          ) : runs.isError ? (
            <p className="text-xs text-red-600 dark:text-red-400">
              {runs.error.message}
            </p>
          ) : (runs.data ?? []).length === 0 ? (
            <p className="rounded border border-slate-200 bg-white p-3 text-center text-[11px] text-slate-400 dark:border-slate-800 dark:bg-slate-900">
              No runs yet. Approve a plan to queue one.
            </p>
          ) : (
            <ul className="space-y-1">
              {(runs.data ?? []).map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedId(item.id);
                      setSearchParams({ run: item.id }, { replace: true });
                    }}
                    className={`w-full rounded-md border p-2 text-left ${
                      selectedId === item.id
                        ? "border-emerald-300 bg-emerald-50/60 dark:border-emerald-900 dark:bg-emerald-950/20"
                        : "border-slate-200 bg-white hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:hover:bg-slate-800"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-xs font-medium">{item.goal}</span>
                      <StatusBadge status={item.status} />
                    </div>
                    <p className="mt-1 text-[10px] text-slate-400">
                      {item.steps.length} step{item.steps.length === 1 ? "" : "s"} ·{" "}
                      {formatDate(item.created_at)}
                    </p>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <main>
          {!selectedId || !run ? (
            <div className="flex h-64 items-center justify-center rounded-lg border border-dashed border-slate-300 text-xs text-slate-400 dark:border-slate-700">
              Select a run to inspect it.
            </div>
          ) : (
            <div className="space-y-3">
              <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-semibold">{run.goal}</h2>
                    <p className="mono mt-1 text-[10px] text-slate-400">
                      run {run.id}
                    </p>
                    <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                      {run.failure_stage ? `${run.failure_stage} failure · ` : ""}
                      {run.completed_at
                        ? `completed ${formatDate(run.completed_at)}`
                        : `created ${formatDate(run.created_at)}`}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={run.status} />
                    {isRunActive(run.status) ? (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => cancel.mutate()}
                        disabled={cancel.isPending}
                      >
                        <Square className="h-3.5 w-3.5" /> Cancel
                      </Button>
                    ) : null}
                  </div>
                </div>
                {run.error ? (
                  <div className="mt-2 flex items-start gap-1.5 rounded border border-red-200 bg-red-50 p-2 text-[11px] text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
                    <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                    {run.error}
                  </div>
                ) : null}
                {(run.references ?? []).length > 0 ? (
                  <p className="mt-2 text-[11px] text-slate-500 dark:text-slate-400">
                    References:{" "}
                    {(run.references ?? [])
                      .map((reference) => `[${reference.number}]`)
                      .join(", ")}
                  </p>
                ) : null}
              </section>

              {run.steps.map((step) => (
                <StepCard
                  key={step.id}
                  step={step}
                  liveLog={liveLogs[step.id] ?? ""}
                />
              ))}

              <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Artifacts
                </h3>
                {artifacts.isPending ? (
                  <Spinner />
                ) : (artifacts.data ?? []).length === 0 ? (
                  <p className="text-[11px] text-slate-400">
                    Artifacts appear after validated outputs are registered.
                  </p>
                ) : (
                  <ul className="space-y-1">
                    {(artifacts.data ?? []).map((artifact) => (
                      <li
                        key={artifact.id}
                        className="flex items-center gap-2 rounded border border-slate-200 px-2 py-1.5 text-[11px] dark:border-slate-800"
                      >
                        {isImageArtifact(artifact.path, artifact.format) ? (
                          <ArtifactThumbnail
                            workspaceId={current.id}
                            artifact={artifact}
                            onOpen={() => setImagePreview(artifact)}
                          />
                        ) : null}
                        <span className="min-w-0 flex-1">
                          <span className="mono block truncate text-slate-700 dark:text-slate-200">
                            {canonicalPath(artifact.path)}
                          </span>
                          <span className="text-[10px] text-slate-400">
                            {artifact.output_group} · {formatBytes(artifact.size_bytes)} ·{" "}
                            {artifact.format || "file"}
                          </span>
                        </span>
                        {isImageArtifact(artifact.path, artifact.format) ? (
                          <button
                            type="button"
                            onClick={() => setImagePreview(artifact)}
                            className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                          >
                            <ZoomIn className="h-3.5 w-3.5" /> Preview
                          </button>
                        ) : null}
                        <a
                          href={api.downloadUrl(current.id, artifact.file_id)}
                          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                        >
                          <Download className="h-3.5 w-3.5" /> Download
                        </a>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Reference
                </h3>
                {(run.references ?? []).length === 0 ? (
                  <p className="text-[11px] text-slate-400">
                    No reference information is available for this run.
                  </p>
                ) : (
                  <div className="space-y-3">
                    {(run.references ?? []).map((reference) => (
                      <div key={reference.number}>
                        <p className="text-[11px] font-semibold text-slate-700 dark:text-slate-200">
                          [{reference.number}] {reference.name}
                        </p>
                        <p className="mt-0.5 whitespace-pre-wrap text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
                          {reference.citation}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <details className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Provenance
                </summary>
                <pre className="mono mt-2 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded bg-slate-950 p-2 text-[10px] text-slate-200">
                  {JSON.stringify(run.provenance, null, 2)}
                </pre>
              </details>
            </div>
          )}
        </main>
      </div>
      <ImagePreviewDialog
        open={Boolean(imagePreview)}
        workspaceId={current.id}
        artifact={imagePreview}
        onClose={() => setImagePreview(null)}
      />
    </div>
  );
}
