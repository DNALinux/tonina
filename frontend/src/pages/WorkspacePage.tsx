import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  Database,
  FolderOpen,
  HardDrive,
  MessageSquare,
  PlayCircle,
  Settings,
} from "lucide-react";
import { api } from "../lib/api";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { Spinner } from "../components/ui/Spinner";

const PROJECT_DIRS = ["data", "references", "results", "scripts", "runs"];

export function CreateWorkspaceCard() {
  const queryClient = useQueryClient();
  const { setCurrentId } = useCurrentWorkspace();
  const [name, setName] = useState("");
  const create = useMutation({
    mutationFn: (workspaceName: string) => api.createWorkspace(workspaceName),
    onSuccess: async (workspace) => {
      await queryClient.invalidateQueries({ queryKey: ["workspaces"] });
      setCurrentId(workspace.id);
    },
  });

  return (
    <div className="flex min-h-full items-center justify-center p-6">
      <div className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-4 flex items-center gap-2">
          <FolderOpen className="h-5 w-5 text-emerald-500" />
          <h1 className="text-base font-semibold">Create your first workspace</h1>
        </div>
        <p className="mb-4 text-sm text-slate-600 dark:text-slate-400">
          A workspace holds your datasets, references, results, scripts, and run
          records. Files stay on this host.
        </p>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (name.trim()) create.mutate(name.trim());
          }}
          className="space-y-3"
        >
          <Input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="e.g. E. coli assembly"
            autoFocus
            required
          />
          {create.isError ? (
            <p role="alert" className="text-xs text-red-600 dark:text-red-400">
              {create.error.message}
            </p>
          ) : null}
          <Button type="submit" className="w-full" disabled={create.isPending}>
            {create.isPending ? <Spinner /> : null}
            Create workspace
          </Button>
        </form>
      </div>
    </div>
  );
}

export function WorkspacePage() {
  const { current, isPending, isError, error } = useCurrentWorkspace();

  if (isPending) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner />
      </div>
    );
  }

  if (isError) {
    return (
      <div className="p-6 text-sm text-red-600 dark:text-red-400">{error.message}</div>
    );
  }

  if (!current) return <CreateWorkspaceCard />;

  return (
    <div className="mx-auto max-w-5xl p-6">
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-xl font-semibold tracking-tight">{current.name}</h1>
            {current.is_default ? (
              <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                default
              </span>
            ) : null}
          </div>
          <p className="mono mt-1 text-xs text-slate-500 dark:text-slate-400">
            /workspace · {current.file_count} file{current.file_count === 1 ? "" : "s"}
          </p>
        </div>
        <Link
          to="/settings"
          className="inline-flex h-9 items-center gap-2 rounded-md border border-slate-300 px-3 text-sm text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          <Settings className="h-4 w-4" /> Workspace settings
        </Link>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <section className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-3 flex items-center gap-2">
            <Database className="h-4 w-4 text-emerald-500" />
            <h2 className="text-sm font-semibold">Project data</h2>
          </div>
          <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
            Use the explorer on the left for uploads, folders, previews, and
            downloads. All paths are workspace-relative; host paths are never exposed.
          </p>
          <ul className="grid grid-cols-2 gap-1.5">
            {PROJECT_DIRS.map((dir) => (
              <li
                key={dir}
                className="mono rounded border border-slate-200 px-2 py-1 text-[11px] text-slate-600 dark:border-slate-800 dark:text-slate-300"
              >
                {dir}/
              </li>
            ))}
          </ul>
        </section>

        <section className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-3 flex items-center gap-2">
            <HardDrive className="h-4 w-4 text-emerald-500" />
            <h2 className="text-sm font-semibold">Resources</h2>
          </div>
          <dl className="space-y-2 text-xs">
            <div className="flex justify-between gap-3">
              <dt className="text-slate-500 dark:text-slate-400">Memory per run</dt>
              <dd className="mono">{current.settings.memory_gb} GB</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-slate-500 dark:text-slate-400">CPU per run</dt>
              <dd className="mono">{current.settings.cpu} vCPU</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-slate-500 dark:text-slate-400">Wall-time limit</dt>
              <dd className="mono">{current.settings.wall_time_seconds} s</dd>
            </div>
          </dl>
        </section>

        <section className="rounded-lg border border-dashed border-slate-300 bg-slate-50/60 p-5 dark:border-slate-700 dark:bg-slate-900/40">
          <div className="mb-2 flex items-center gap-2">
            <MessageSquare className="h-4 w-4 text-slate-400" />
            <h2 className="text-sm font-semibold text-slate-600 dark:text-slate-300">
              Assistant
            </h2>
          </div>
          <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
            Streaming chat is available in the main workspace view. Reviewable
            analysis plans and execution arrive in Phase 3.
          </p>
          <Link
            to="/"
            className="inline-flex h-8 items-center rounded-md bg-emerald-600 px-3 text-xs font-medium text-white hover:bg-emerald-500"
          >
            Open chat
          </Link>
        </section>

        <section className="rounded-lg border border-dashed border-slate-300 bg-slate-50/60 p-5 dark:border-slate-700 dark:bg-slate-900/40">
          <div className="mb-2 flex items-center gap-2">
            <PlayCircle className="h-4 w-4 text-slate-400" />
            <h2 className="text-sm font-semibold text-slate-600 dark:text-slate-300">
              Execution
            </h2>
          </div>
          <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
            Review and approve validated plans for execution under rootless Podman.
            Runs, live logs, validation, and provenance are available now.
          </p>
          <Link
            to="/plans"
            className="inline-flex h-8 items-center rounded-md border border-slate-300 px-3 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            Plan review
          </Link>
        </section>
      </div>
    </div>
  );
}
