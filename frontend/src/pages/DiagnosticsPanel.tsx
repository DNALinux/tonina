import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { api } from "../lib/api";
import { formatBytes, formatDate } from "../lib/format";
import { Button } from "../components/ui/Button";
import { Spinner } from "../components/ui/Spinner";

function Row({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="flex items-center justify-between gap-4 border-b border-slate-100 py-1.5 last:border-0 dark:border-slate-800">
      <dt className="text-xs text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="mono text-xs text-slate-800 dark:text-slate-200">{value}</dd>
    </div>
  );
}

export function DiagnosticsPanel() {
  const status = useQuery({ queryKey: ["system-status"], queryFn: api.systemStatus });
  const inference = useQuery({
    queryKey: ["inference-status"],
    queryFn: api.inferenceStatus,
    refetchInterval: 60000,
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Sanitized runtime status. Host paths and credentials are never returned.
        </p>
        <Button variant="secondary" size="sm" onClick={() => status.refetch()}>
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </Button>
      </div>

      {status.isPending ? (
        <div className="flex h-24 items-center justify-center">
          <Spinner />
        </div>
      ) : status.isError ? (
        <p className="text-sm text-red-600 dark:text-red-400">{status.error.message}</p>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Application
            </h3>
            <dl>
              <Row label="DNALinux" value={status.data.app_version} />
              <Row label="Django" value={status.data.django_version} />
              <Row label="Python" value={status.data.python_version} />
              <Row label="Debug mode" value={status.data.debug ? "on" : "off"} />
              <Row label="Server time" value={formatDate(status.data.server_time)} />
            </dl>
          </section>

          <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Database
            </h3>
            <dl>
              <Row label="Engine" value={status.data.database.engine} />
              <Row label="Journal mode" value={status.data.database.journal_mode ?? "—"} />
              <Row label="Size" value={formatBytes(status.data.database.size_bytes)} />
            </dl>
          </section>

          <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Assistant runtime
            </h3>
            {inference.isPending ? (
              <div className="flex h-16 items-center justify-center">
                <Spinner />
              </div>
            ) : inference.isError ? (
              <p className="text-xs text-red-600 dark:text-red-400">
                {inference.error.message}
              </p>
            ) : (
              <dl>
                <Row
                  label="Hermes reachable"
                  value={inference.data.hermes.reachable ? "yes" : "no"}
                />
                <Row label="Hermes version" value={inference.data.hermes.version ?? "—"} />
                <Row
                  label="Provider"
                  value={inference.data.hermes.provider ?? "—"}
                />
                <Row
                  label="Model"
                  value={inference.data.hermes.model ?? "—"}
                />
                <Row
                  label="Ollama reachable"
                  value={inference.data.ollama.reachable ? "yes" : "no"}
                />
                {inference.data.hermes.provider === "ollama-launch" ? (
                  <>
                    <Row
                      label="Ollama model kind"
                      value={inference.data.ollama.model_kind}
                    />
                    <Row
                      label="Tool calling"
                      value={
                        inference.data.ollama.tool_calling === null
                          ? "—"
                          : inference.data.ollama.tool_calling
                            ? "yes"
                            : "no"
                      }
                    />
                  </>
                ) : (
                  <Row label="Ollama status" value="not applicable for current provider" />
                )}
                <Row
                  label="Chat ready"
                  value={
                    inference.data.chat.ready
                      ? "yes"
                      : inference.data.chat.reason ?? "no"
                  }
                />
              </dl>
            )}
          </section>

          <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Storage
            </h3>
            <dl>
              <Row
                label="Workspace root"
                value={status.data.storage.workspace_root_exists ? "available" : "missing"}
              />
              <Row label="Workspaces" value={status.data.workspaces} />
              <Row label="Files present" value={status.data.files.present} />
              <Row label="Files missing" value={status.data.files.missing} />
            </dl>
          </section>

          <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Deferred components
            </h3>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Hermes chat and Ollama status are live. Podman, the tool catalog,
              plans, runs, and the DNALinux MCP tool surface are not wired yet
              (Phases 3–4).
            </p>
          </section>
        </div>
      )}
    </div>
  );
}
