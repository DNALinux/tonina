import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { AlertTriangle, Check, Moon, RefreshCw, Sun, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { useThemeStore } from "../store/theme";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { Spinner } from "../components/ui/Spinner";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Modal } from "../components/ui/Modal";
import { PageCloseLink } from "../components/PageCloseLink";
import { DiagnosticsPanel } from "./DiagnosticsPanel";
import { CatalogsPanel } from "../components/CatalogsPanel";
import { S3SettingsPanel } from "../components/S3SettingsPanel";

type Tab = "general" | "catalogs" | "appearance" | "s3" | "diagnostics";

const numberValue = (value: string) => (value.trim() === "" ? NaN : Number(value));

export function SettingsPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const { current, isPending, setCurrentId } = useCurrentWorkspace();
  const [tab, setTab] = useState<Tab>(
    searchParams.get("tab") === "catalogs" ? "catalogs" : "general",
  );
  const [name, setName] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [memoryGb, setMemoryGb] = useState("4");
  const [cpu, setCpu] = useState("2");
  const [wallTime, setWallTime] = useState("3600");
  const [instructions, setInstructions] = useState("");
  const [replyAfterRuns, setReplyAfterRuns] = useState(true);
  const [formError, setFormError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [providerChoice, setProviderChoice] = useState("");
  const [modelChoice, setModelChoice] = useState("");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [modelError, setModelError] = useState<string | null>(null);
  const [modelSaved, setModelSaved] = useState(false);
  const [anthropicWarningOpen, setAnthropicWarningOpen] = useState(false);
  const autoRefreshedProvider = useRef<string | null>(null);
  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);

  const modelOptions = useQuery({
    queryKey: ["inference-model"],
    queryFn: api.inferenceModel,
  });

  useEffect(() => {
    if (!current) return;
    setName(current.name);
    setIsDefault(current.is_default);
    setMemoryGb(String(current.settings.memory_gb));
    setCpu(String(current.settings.cpu));
    setWallTime(String(current.settings.wall_time_seconds));
    setInstructions(current.settings.agent_instructions ?? "");
    setReplyAfterRuns(current.settings.reply_after_runs ?? true);
  }, [current]);

  // Saving reloads the workspace, so do not clear its result on every change.
  useEffect(() => {
    setSaved(false);
    setFormError(null);
  }, [current?.id]);

  useEffect(() => {
    if (!modelOptions.data) return;
    const data = modelOptions.data;
    if (!providerChoice) {
      setProviderChoice(data.provider ?? Object.keys(data.providers ?? {})[0] ?? "ollama-launch");
    }
    // Keep modelChoice in sync when provider changes externally, but don't clobber user selection unnecessarily.
    if (!modelChoice) {
      setModelChoice(data.current ?? data.models[0] ?? "");
    }
  }, [modelOptions.data]);

  // Refresh the Anthropic model catalog the first time that provider is selected
  // (when a key is already stored) and whenever the user switches back to it.
  useEffect(() => {
    if (providerChoice !== "anthropic") {
      autoRefreshedProvider.current = null;
      return;
    }
    if (!modelOptions.data?.anthropic_key_configured) return;
    if (autoRefreshedProvider.current === "anthropic") return;
    autoRefreshedProvider.current = "anthropic";
    refreshModels.mutate();
  }, [providerChoice, modelOptions.data?.anthropic_key_configured]);

  // When providerChoice changes, default modelChoice to first model of that provider if current not in it.
  useEffect(() => {
    if (!modelOptions.data || !providerChoice) return;
    const prov = modelOptions.data.providers?.[providerChoice];
    if (!prov) return;
    const models = prov.models ?? [];
    if (models.length && !models.includes(modelChoice)) {
      // If current model belongs to this provider, prefer it
      if (modelOptions.data.provider === providerChoice && modelOptions.data.current && models.includes(modelOptions.data.current)) {
        setModelChoice(modelOptions.data.current);
      } else {
        setModelChoice(models[0]);
      }
    }
  }, [providerChoice]);

  const refreshModels = useMutation({
    mutationFn: api.refreshInferenceModels,
    onSuccess: (data) => {
      queryClient.setQueryData(["inference-model"], data);
      const models = data.providers?.[providerChoice]?.models ?? [];
      if (models.length && !models.includes(modelChoice)) {
        if (data.current && models.includes(data.current)) {
          setModelChoice(data.current);
        } else {
          setModelChoice(models[0]);
        }
      }
      setModelError(null);
    },
    onError: (error) => setModelError(error.message),
  });

  const changeModel = useMutation({
    mutationFn: () => api.updateInferenceModel(modelChoice, providerChoice || undefined, apiKeyInput || undefined),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["inference-model"] }),
        queryClient.invalidateQueries({ queryKey: ["inference-status"] }),
      ]);
      setModelSaved(true);
      setModelError(null);
      setApiKeyInput("");
    },
    onError: (error) => {
      setModelSaved(false);
      setModelError(error.message);
    },
  });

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
        reply_after_runs: replyAfterRuns,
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
        <div className="flex items-start justify-between gap-3">
          <h1 className="text-lg font-semibold">Settings</h1>
          <PageCloseLink label="Close settings" />
        </div>
        <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
          Create a workspace first; settings are scoped to the active workspace.
        </p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-4xl p-6">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Settings</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            {current.name}
          </p>
        </div>
        <PageCloseLink label="Close settings" />
      </div>

      <div className="mt-5 flex gap-1 border-b border-slate-200 dark:border-slate-800">
        {(
          [
            ["general", "General"],
            ["catalogs", "Catalogs"],
            ["appearance", "Appearance"],
            ["s3", "S3 Storage"],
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
              <h2 className="mb-1 text-sm font-semibold">Assistant model (global)</h2>
              <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
                Applies to every workspace and conversation. Applying a model updates
                Hermes configuration and restarts the Hermes gateway. You can switch
                between Ollama and Anthropic at any time — the Anthropic key is kept in{" "}
                <span className="mono">.env</span>.
              </p>
              {modelOptions.isPending ? (
                <div className="flex h-16 items-center justify-center">
                  <Spinner />
                </div>
              ) : modelOptions.isError ? (
                <p className="text-xs text-red-600 dark:text-red-400">
                  {modelOptions.error.message}
                </p>
              ) : (
                <div className="space-y-3">
                  {modelOptions.data.providers && Object.keys(modelOptions.data.providers).length > 0 ? (
                    <label className="block space-y-1.5">
                      <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                        Provider
                      </span>
                      <select
                        value={providerChoice}
                        onChange={(event) => {
                          setProviderChoice(event.target.value);
                          setModelSaved(false);
                          setModelError(null);
                        }}
                        disabled={changeModel.isPending || !modelOptions.data.can_change}
                        className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                      >
                        {Object.entries(modelOptions.data.providers).map(([key, prov]) => (
                          <option key={key} value={key}>
                            {prov.name} ({key})
                            {key === modelOptions.data.provider ? " — current" : ""}
                          </option>
                        ))}
                      </select>
                    </label>
                  ) : null}

                  <div className="flex flex-wrap items-end gap-3">
                    <label className="min-w-[16rem] flex-1 space-y-1.5">
                      <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                        Model
                      </span>
                      <select
                        value={modelChoice}
                        onChange={(event) => {
                          setModelChoice(event.target.value);
                          setModelSaved(false);
                          setModelError(null);
                        }}
                        disabled={
                          !modelOptions.data.can_change || changeModel.isPending
                        }
                        className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                      >
                        {(providerChoice && modelOptions.data.providers?.[providerChoice]
                          ? modelOptions.data.providers[providerChoice].models
                          : modelOptions.data.models
                        ).map((model) => (
                          <option key={model} value={model}>
                            {model}
                            {model === modelOptions.data.current ? " (current)" : ""}
                          </option>
                        ))}
                      </select>
                    </label>
                    {providerChoice === "anthropic" ? (
                      <Button
                        variant="outline"
                        onClick={() => refreshModels.mutate()}
                        disabled={refreshModels.isPending || changeModel.isPending}
                        title="Fetch the current model list from Anthropic"
                      >
                        {refreshModels.isPending ? (
                          <Spinner />
                        ) : (
                          <RefreshCw className="h-3.5 w-3.5" />
                        )}
                        Refresh models
                      </Button>
                    ) : null}
                    <Button
                      onClick={() => {
                        if (providerChoice === "anthropic") {
                          setAnthropicWarningOpen(true);
                        } else {
                          changeModel.mutate();
                        }
                      }}
                      disabled={
                        !modelOptions.data.can_change ||
                        !modelChoice ||
                        (modelChoice === modelOptions.data.current &&
                          providerChoice === modelOptions.data.provider &&
                          !apiKeyInput) ||
                        changeModel.isPending
                      }
                    >
                      {changeModel.isPending ? <Spinner /> : null}
                      Apply model
                    </Button>
                  </div>

                  {providerChoice === "anthropic" ? (
                    <div className="space-y-1.5">
                      <label className="block space-y-1.5">
                        <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                          Anthropic API key {modelOptions.data.anthropic_key_configured ? "(configured: ••••••••)" : "(not configured)"}
                        </span>
                        <div className="flex gap-2">
                          <Input
                            type={showKey ? "text" : "password"}
                            value={apiKeyInput}
                            onChange={(event) => {
                              setApiKeyInput(event.target.value);
                              setModelSaved(false);
                              setModelError(null);
                            }}
                            placeholder={
                              modelOptions.data.anthropic_key_configured
                                ? "•••••••• — leave blank to keep existing key"
                                : "sk-ant-..."
                            }
                            className="flex-1"
                          />
                          <Button
                            variant="outline"
                            size="sm"
                            type="button"
                            onClick={() => setShowKey(!showKey)}
                          >
                            {showKey ? "Hide" : "Show"}
                          </Button>
                        </div>
                      </label>
                      <p className="text-xs text-slate-500 dark:text-slate-400">
                        Stored in <span className="mono">.env</span> as{" "}
                        <span className="mono">DNALINUX_ANTHROPIC_API_KEY</span>; never shown again.
                        You can switch back to Ollama at any time — the key is kept.
                      </p>
                    </div>
                  ) : null}

                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Provider:{" "}
                    <span className="mono">{modelOptions.data.provider ?? "—"}</span>
                    {" · "}Current:{" "}
                    <span className="mono">{modelOptions.data.current ?? "—"}</span>
                    {modelOptions.data.anthropic_key_configured ? (
                      <>{" · "}Anthropic key: <span className="mono">configured</span></>
                    ) : null}
                  </p>
                  {!modelOptions.data.can_change && modelOptions.data.reason ? (
                    <p className="text-xs text-amber-600 dark:text-amber-400">
                      {modelOptions.data.reason}
                    </p>
                  ) : null}
                  {modelError ? (
                    <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 p-3 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                      {modelError}
                    </div>
                  ) : null}
                  {modelSaved ? (
                    <span className="inline-flex items-center gap-1 text-xs text-emerald-600 dark:text-emerald-400">
                      <Check className="h-3.5 w-3.5" /> Model updated
                    </span>
                  ) : null}
                </div>
              )}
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

            <section className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
              <h2 className="mb-1 text-sm font-semibold">When a run ends</h2>
              <label className="flex items-start gap-3">
                <input
                  type="checkbox"
                  checked={replyAfterRuns}
                  onChange={(event) => setReplyAfterRuns(event.target.checked)}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300 text-emerald-600"
                />
                <span className="text-xs">
                  <span className="block font-medium">
                    The assistant replies in the chat
                  </span>
                  <span className="text-slate-500 dark:text-slate-400">
                    It says how the run went and what each result file is for. This
                    applies to plans that came from a chat and uses the assistant model
                    once per run.
                  </span>
                </span>
              </label>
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
                Removes the workspace record and its host directory, including local
                files. Objects in the workspace's S3 prefix are preserved. This cannot
                be undone.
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

        {tab === "catalogs" ? <CatalogsPanel /> : null}

        {tab === "s3" ? <S3SettingsPanel /> : null}

        {tab === "diagnostics" ? <DiagnosticsPanel /> : null}
      </div>

      <ConfirmDialog
        open={deleteOpen}
        title="Delete workspace"
        message={`Delete “${current.name}” and its local files? S3 objects in its bucket prefix are kept. This cannot be undone.`}
        confirmLabel="Delete workspace"
        busy={remove.isPending}
        error={formError}
        onCancel={() => setDeleteOpen(false)}
        onConfirm={() => remove.mutate()}
      />

      <Modal
        open={anthropicWarningOpen}
        title="Warning: Anthropic Biological Safety Restrictions"
        onClose={() => setAnthropicWarningOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setAnthropicWarningOpen(false)}>
              Cancel
            </Button>
            <Button
              onClick={() => {
                setAnthropicWarningOpen(false);
                changeModel.mutate();
              }}
              disabled={changeModel.isPending}
            >
              {changeModel.isPending ? <Spinner /> : null}
              Accept
            </Button>
          </>
        }
      >
        <div className="space-y-3 text-sm text-slate-600 dark:text-slate-300">
          <p>
            Anthropic enforces strict safety safeguards on biological and life sciences
            applications. These restrictions may affect legitimate bioinformatics and
            scientific research tasks, causing requests to be refused, responses to be
            limited, or workflows to fail.
          </p>
          <p>
            DNALinux cannot override these restrictions or guarantee that Anthropic models
            will successfully complete biological tasks.
          </p>
          <p>If you experience these limitations, consider switching to another AI provider.</p>
        </div>
      </Modal>
    </div>
  );
}
