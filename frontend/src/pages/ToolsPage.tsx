import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertTriangle, Check, PlayCircle, Wrench } from "lucide-react";
import { api } from "../lib/api";
import type { ToolVersion } from "../lib/types";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { PageCloseLink } from "../components/PageCloseLink";
import { Button } from "../components/ui/Button";
import { Spinner } from "../components/ui/Spinner";

const STATUS_STYLE: Record<string, string> = {
  available:
    "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  disabled: "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  not_integrated:
    "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
};

const STATUS_LABEL: Record<string, string> = {
  available: "Available",
  disabled: "Disabled by admin",
  not_integrated: "Not yet integrated",
};

function ToolVersionCard({
  version,
  workspaceId,
}: {
  version: ToolVersion;
  workspaceId: string | null;
}) {
  const [result, setResult] = useState<{
    ok: boolean;
    output: string;
  } | null>(null);
  const validate = useMutation({
    mutationFn: () => api.validateTool(version.id, workspaceId!),
    onSuccess: (data) =>
      setResult({
        ok: data.ok,
        output: data.output ?? `exit ${data.exit_code ?? "?"}`,
      }),
    onError: (error) => setResult({ ok: false, output: error.message }),
  });

  const runnable = version.support_status === "available";

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">{version.display_name}</h3>
          <p className="mono mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
            {version.image_ref}
          </p>
          <p
            className="mono mt-0.5 max-w-[420px] truncate text-[10px] text-slate-400"
            title={version.image_digest || "no pinned digest"}
          >
            {version.image_digest || "no pinned digest"}
          </p>
        </div>
        <span
          className={`rounded-full px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide ${
            STATUS_STYLE[version.support_status] ?? STATUS_STYLE.not_integrated
          }`}
        >
          {STATUS_LABEL[version.support_status] ?? version.support_status}
        </span>
      </div>

      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <div>
          <h4 className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Input slots
          </h4>
          <ul className="mt-1 space-y-1 text-[11px] text-slate-600 dark:text-slate-300">
            {version.slots.map((slot) => (
              <li key={slot.name} className="mono">
                {slot.name} · {slot.cardinality}
                {slot.required ? " · required" : ""}
                {slot.required_when
                  ? ` · when ${slot.required_when.parameter}=${JSON.stringify(slot.required_when.equals)}`
                  : ""}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h4 className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Output groups
          </h4>
          <ul className="mt-1 space-y-1 text-[11px] text-slate-600 dark:text-slate-300">
            {version.output_groups.map((group) => (
              <li key={group.name} className="mono">
                {group.name} · {group.cardinality}
              </li>
            ))}
          </ul>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-3 text-[10px] text-slate-400">
        <span>
          {version.resources.memory_gb ?? "?"} GB · {version.resources.cpu ?? "?"} vCPU ·{" "}
          {version.resources.wall_time_seconds ?? "?"} s
        </span>
        <span>network {version.network ? "on" : "off"}</span>
        <span className="mono">catalog {version.catalog_revision}</span>
        {runnable ? (
          <Button
            size="sm"
            variant="outline"
            className="ml-auto"
            onClick={() => validate.mutate()}
            disabled={!workspaceId || validate.isPending}
            title={
              workspaceId
                ? "Run the tool's smoke command"
                : "Create a workspace to run smoke tests"
            }
          >
            {validate.isPending ? (
              <Spinner className="h-3.5 w-3.5" />
            ) : (
              <PlayCircle className="h-3.5 w-3.5" />
            )}
            Smoke test
          </Button>
        ) : null}
      </div>

      {result ? (
        <div
          className={
            result.ok
              ? "mt-2 rounded border border-emerald-200 bg-emerald-50 p-2 text-[11px] text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300"
              : "mt-2 rounded border border-red-200 bg-red-50 p-2 text-[11px] text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
          }
        >
          <div className="mb-1 flex items-center gap-1 font-medium">
            {result.ok ? <Check className="h-3 w-3" /> : <AlertTriangle className="h-3 w-3" />}
            {result.ok ? "Smoke test passed" : "Smoke test failed"}
          </div>
          <pre className="mono max-h-32 overflow-auto whitespace-pre-wrap break-words">
            {result.output || "(no output)"}
          </pre>
        </div>
      ) : null}
    </section>
  );
}

export function ToolsPage() {
  const { current } = useCurrentWorkspace();
  const tools = useQuery({ queryKey: ["tools"], queryFn: api.listTools });
  const catalogs = useQuery({ queryKey: ["catalogs"], queryFn: api.catalogs });
  const [showAll, setShowAll] = useState(false);
  const allowed = catalogs.data?.allowed_tools ?? null;
  const all = tools.data ?? [];
  const visible =
    allowed === null || showAll
      ? all
      : all.filter((tool) => allowed.includes(tool.slug));

  return (
    <div className="mx-auto max-w-5xl p-6">
      <div className="mb-5 flex items-start justify-between gap-3">
        <div className="flex items-center gap-2">
          <Wrench className="h-5 w-5 text-emerald-500" />
          <div>
            <h1 className="text-xl font-semibold tracking-tight">Tool catalog</h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Pinned versions from the repository catalog. Only Available tools can be
              used in a plan.
            </p>
          </div>
        </div>
        <PageCloseLink label="Close tool catalog" />
      </div>

      {allowed !== null ? (
        <label className="mb-4 flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
          <input
            type="checkbox"
            checked={showAll}
            onChange={(event) => setShowAll(event.target.checked)}
            className="h-4 w-4 rounded border-slate-300 text-emerald-600"
          />
          Also show tools outside my catalogs. To use them in chat, change your
          selection in Settings → Catalogs.
        </label>
      ) : null}

      {tools.isPending || catalogs.isPending ? (
        <div className="flex h-24 items-center justify-center">
          <Spinner />
        </div>
      ) : tools.isError ? (
        <p className="text-sm text-red-600 dark:text-red-400">{tools.error.message}</p>
      ) : (
        <div className="space-y-4">
          {visible.length === 0 ? (
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Your catalogs have no tools.
            </p>
          ) : null}
          {visible.map((tool) => (
            <div key={tool.id}>
              <div className="mb-2">
                <h2 className="text-sm font-semibold">{tool.name}</h2>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">
                  {tool.category} · {tool.description}
                </p>
              </div>
              <div className="grid gap-3">
                {tool.versions.map((version) => (
                  <ToolVersionCard
                    key={version.id}
                    version={version}
                    workspaceId={current?.id ?? null}
                  />
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
