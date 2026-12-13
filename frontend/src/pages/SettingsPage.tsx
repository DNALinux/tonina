import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, Check, Moon, Sun, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { useThemeStore } from "../store/theme";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { Spinner } from "../components/ui/Spinner";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { DiagnosticsPanel } from "./DiagnosticsPanel";

type Tab = "general" | "appearance" | "diagnostics";

const numberValue = (value: string) => (value.trim() === "" ? NaN : Number(value));

export function SettingsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { current, isPending, setCurrentId } = useCurrentWorkspace();
  const [tab, setTab] = useState<Tab>("general");
  const [name, setName] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [memoryGb, setMemoryGb] = useState("4");
  const [cpu, setCpu] = useState("2");
  const [wallTime, setWallTime] = useState("3600");
  const [instructions, setInstructions] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);

  useEffect(() => {
    if (!current) return;
    setName(current.name);
    setIsDefault(current.is_default);
    setMemoryGb(String(current.settings.memory_gb));
    setCpu(String(current.settings.cpu));
    setWallTime(String(current.settings.wall_time_seconds));
    setInstructions(current.settings.agent_instructions ?? "");
    setSaved(false);
    setFormError(null);
  }, [current]);

  const save = useMutation({
    mutationFn: async () => {
      if (!current) throw new Error("No workspace selected.");
      const memory = numberValue(memoryGb);
      const cpus = numberValue(cpu);
      const wall = numberValue(wallTime);
      if (!(memory > 0) || !(cpus > 0) || !(wall > 0)) {
        throw new Error("Memory, CPU, and wall-time limits must be positive numbers.");
      }
      await api.updateWorkspace(current.id, {
        name: name.trim(),
        is_default: isDefault,
      });
      await api.updateSettings(current.id, {
        memory_gb: memory,
        cpu: cpus,
        wall_time_seconds: Math.round(wall),
        agent_instructions: instructions,
      });
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["workspaces"] });
      setSaved(true);
      setFormError(null);
    },
    onError: (error) => {
      setSaved(false);
      setFormError(error.message);
    },
  });

  const remove = useMutation({
    mutationFn: async () => {
      if (!current) return;
      await api.deleteWorkspace(current.id);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["workspaces"] });
      setCurrentId(null);
      setDeleteOpen(false);
      navigate("/");
    },
    onError: (error) => setFormError(error.message),
  });

  if (isPending) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner />
      </div>
    );
  }

  if (!current) {
    return (
      <div className="p-6">
        <h1 className="text-lg font-semibold">Settings</h1>
        <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
          Create a workspace first; settings are scoped to the active workspace.
        </p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-4xl p-6">
      <h1 className="text-xl font-semibold tracking-tight">Settings</h1>
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        {current.name}
      </p>

      <div className="mt-5 flex gap-1 border-b border-slate-200 dark:border-slate-800">
        {(
          [
            ["general", "General"],
            ["appearance", "Appearance"],
            ["diagnostics", "About & Diagnostics"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={
              tab === key
                ? "border-b-2 border-emerald-500 px-3 py-2 text-sm font-medium text-slate-900 dark:text-slate-100"
                : "border-b-2 border-transparent px-3 py-2 text-sm text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
            }
          >
            {label}
          </button>
        ))}
      </div>

      <div className="mt-5">
        {tab === "general" ? (
          <div className="space-y-5">
            <section className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
              <h2 className="mb-3 text-sm font-semibold">Workspace</h2>
              <div className="grid gap-4 md:grid-cols-2">
                <label className="space-y-1.5">
                  <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                    Name
                  </span>
                  <Input value={name} onChange={(event) => setName(event.target.value)} />
                </label>
                <label className="flex items-end gap-2 pb-2 text-xs text-slate-600 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={isDefault}
                    onChange={(event) => setIsDefault(event.target.checked)}
                    className="h-4 w-4 rounded border-slate-300 text-emerald-600"
                  />
                  Make this the default workspace
                </label>
              </div>
            </section>

            <section className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
              <h2 className="mb-1 text-sm font-semibold">Per-run limits</h2>
              <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
                Applied to approved runs in Phase 3. Values are stored now so the
                workspace contract is stable.
              </p>
              <div className="grid gap-4 md:grid-cols-3">
                <label className="space-y-1.5">
                  <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                    Memory (GB)
                  </span>
                  <Input
                    type="number"
                    min={0.5}
                    step={0.5}
                    value={memoryGb}
                    onChange={(event) => setMemoryGb(event.target.value)}
                  />
                </label>
                <label className="space-y-1.5">
                  <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                    CPU (vCPU)
                  </span>
                  <Input
                    type="number"
                    min={0.1}
                    step={0.1}
                    value={cpu}
                    onChange={(event) => setCpu(event.target.value)}
                  />
                </label>
                <label className="space-y-1.5">
                  <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                    Wall time (seconds)
                  </span>
                  <Input
                    type="number"
                    min={30}
                    step={30}
                    value={wallTime}
                    onChange={(event) => setWallTime(event.target.value)}
                  />
                </label>
              </div>
            </section>

            <section className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
              <h2 className="mb-1 text-sm font-semibold">Agent instructions</h2>
              <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
                Stored in the database, never read from files inside the workspace.
                Injected into the assistant context in Phase 2.
              </p>
              <textarea
                value={instructions}
                onChange={(event) => setInstructions(event.target.value)}
                rows={4}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                placeholder="e.g. Prefer conservative assembly parameters and always report tool versions."
              />
            </section>

            {formError ? (
              <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 p-3 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                {formError}
              </div>
            ) : null}

            <div className="flex items-center gap-3">
              <Button onClick={() => save.mutate()} disabled={save.isPending}>
                {save.isPending ? <Spinner /> : null}
                Save changes
              </Button>
              {saved ? (
                <span className="inline-flex items-center gap-1 text-xs text-emerald-600 dark:text-emerald-400">
                  <Check className="h-3.5 w-3.5" /> Saved
                </span>
              ) : null}
            </div>

            <section className="rounded-lg border border-red-200 bg-red-50/50 p-5 dark:border-red-950 dark:bg-red-950/20">
              <h2 className="mb-1 text-sm font-semibold text-red-700 dark:text-red-300">
                Delete workspace
              </h2>
              <p className="mb-3 text-xs text-red-600/80 dark:text-red-400/80">
                Removes the workspace record and its host directory, including all
                files. This cannot be undone.
              </p>
              <Button variant="danger" size="sm" onClick={() => setDeleteOpen(true)}>
                <Trash2 className="h-3.5 w-3.5" /> Delete “{current.name}”
              </Button>
            </section>
          </div>
        ) : null}

        {tab === "appearance" ? (
          <section className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
            <h2 className="mb-3 text-sm font-semibold">Theme</h2>
            <div className="flex gap-2">
              <Button
                variant={theme === "dark" ? "default" : "outline"}
                onClick={() => setTheme("dark")}
              >
                <Moon className="h-4 w-4" /> Dark
              </Button>
              <Button
                variant={theme === "light" ? "default" : "outline"}
                onClick={() => setTheme("light")}
              >
                <Sun className="h-4 w-4" /> Light
              </Button>
            </div>
            <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
              Dark mode is the default, per the workspace design.
            </p>
          </section>
        ) : null}

        {tab === "diagnostics" ? <DiagnosticsPanel /> : null}
      </div>

      <ConfirmDialog
        open={deleteOpen}
        title="Delete workspace"
        message={`Delete “${current.name}” and every file in it? This cannot be undone.`}
        confirmLabel="Delete workspace"
        busy={remove.isPending}
        error={formError}
        onCancel={() => setDeleteOpen(false)}
        onConfirm={() => remove.mutate()}
      />
    </div>
  );
}
