import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, Cloud, RefreshCw } from "lucide-react";
import { api } from "../lib/api";
import type { S3SettingsUpdate } from "../lib/types";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { Spinner } from "./ui/Spinner";
import { ConfirmDialog } from "./ConfirmDialog";

const credentialLabels: Record<string, string> = {
  ui_keys: "Access keys saved in host config",
  env_keys: "Access keys from .env",
  iam_role: "EC2 instance role (no keys)",
};

export function S3SettingsPanel() {
  const queryClient = useQueryClient();
  const settings = useQuery({ queryKey: ["s3-settings"], queryFn: api.s3Settings });
  const status = useQuery({
    queryKey: ["s3-status"],
    queryFn: api.s3Status,
    refetchInterval: 5000,
  });

  const [enabled, setEnabled] = useState(false);
  const [bucket, setBucket] = useState("");
  const [prefix, setPrefix] = useState("");
  const [region, setRegion] = useState("");
  const [endpointUrl, setEndpointUrl] = useState("");
  const [accessKeyId, setAccessKeyId] = useState("");
  const [secretKey, setSecretKey] = useState("");
  const [forcePathStyle, setForcePathStyle] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [resetOpen, setResetOpen] = useState(false);

  useEffect(() => {
    if (!settings.data) return;
    const data = settings.data;
    setEnabled(data.enabled);
    setBucket(data.bucket);
    setPrefix(data.prefix);
    setRegion(data.region);
    setEndpointUrl(data.endpoint_url);
    setAccessKeyId(data.access_key_id);
    setSecretKey("");
    setForcePathStyle(data.force_path_style);
    setSaved(false);
  }, [settings.data]);

  function payload(): S3SettingsUpdate {
    const body: S3SettingsUpdate = {
      enabled,
      bucket,
      prefix,
      region,
      endpoint_url: endpointUrl,
      access_key_id: accessKeyId,
      force_path_style: forcePathStyle,
    };
    if (secretKey) body.secret_access_key = secretKey;
    return body;
  }

  async function refresh() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["s3-settings"] }),
      queryClient.invalidateQueries({ queryKey: ["s3-status"] }),
      queryClient.invalidateQueries({ queryKey: ["files"] }),
    ]);
  }

  const save = useMutation({
    mutationFn: () => api.updateS3Settings(payload()),
    onSuccess: async () => {
      await refresh();
      setSaved(true);
      setFormError(null);
      setNotice(null);
      setSecretKey("");
    },
    onError: (error) => {
      setSaved(false);
      setFormError(error.message);
      setNotice(null);
    },
  });

  const test = useMutation({
    mutationFn: () => api.testS3(payload()),
    onSuccess: (result) => {
      setFormError(null);
      setNotice(result.message);
      setSaved(false);
    },
    onError: (error) => {
      setNotice(null);
      setFormError(error.message);
    },
  });

  const reset = useMutation({
    mutationFn: () => api.resetS3Settings(),
    onSuccess: async () => {
      await refresh();
      setResetOpen(false);
      setSaved(false);
      setFormError(null);
      setNotice("Reset to environment defaults.");
    },
    onError: (error) => {
      setResetOpen(false);
      setFormError(error.message);
    },
  });

  const clearKeys = useMutation({
    mutationFn: () => api.updateS3Settings({ clear_keys: true }),
    onSuccess: async () => {
      await refresh();
      setSaved(false);
      setFormError(null);
      setNotice("UI access keys cleared; using .env or the EC2 instance role.");
      setSecretKey("");
    },
    onError: (error) => setFormError(error.message),
  });

  const config = settings.data;
  const mode = config?.credential_mode ?? "iam_role";

  if (settings.isPending) {
    return (
      <div className="flex h-32 items-center justify-center">
        <Spinner />
      </div>
    );
  }

  if (settings.isError) {
    return (
      <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 p-3 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        {settings.error.message}
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <section className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-1 flex items-center gap-2">
          <Cloud className="h-4 w-4 text-sky-600 dark:text-sky-400" />
          <h2 className="text-sm font-semibold">S3 Storage (global)</h2>
        </div>
        <p className="mb-4 text-xs text-slate-500 dark:text-slate-400">
          Mounts the bucket into every workspace at <span className="mono">s3/</span>
          {" "}using each workspace's own prefix. `.env` provides defaults; values
          saved here override them. Secrets stay in a mode-0600 host state file and
          are never returned by the API.
        </p>

        <div className="space-y-4">
          <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(event) => {
                setEnabled(event.target.checked);
                setSaved(false);
              }}
              className="h-4 w-4 rounded border-slate-300 text-emerald-600"
            />
            Enable S3 workspace storage
          </label>

          <div className="grid gap-4 md:grid-cols-2">
            <label className="space-y-1.5">
              <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                Bucket
              </span>
              <Input
                value={bucket}
                onChange={(event) => {
                  setBucket(event.target.value);
                  setSaved(false);
                }}
                placeholder="my-tonina-bucket"
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                Base prefix (optional)
              </span>
              <Input
                value={prefix}
                onChange={(event) => {
                  setPrefix(event.target.value);
                  setSaved(false);
                }}
                placeholder="tonina"
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                Region
              </span>
              <Input
                value={region}
                onChange={(event) => {
                  setRegion(event.target.value);
                  setSaved(false);
                }}
                placeholder="us-east-1"
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                Custom endpoint URL (optional)
              </span>
              <Input
                value={endpointUrl}
                onChange={(event) => {
                  setEndpointUrl(event.target.value);
                  setSaved(false);
                }}
                placeholder="https://s3.example.com"
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                Access key ID
              </span>
              <Input
                value={accessKeyId}
                onChange={(event) => {
                  setAccessKeyId(event.target.value);
                  setSaved(false);
                }}
                placeholder="Leave blank for EC2 instance role"
                autoComplete="off"
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                Secret access key
              </span>
              <Input
                type="password"
                value={secretKey}
                onChange={(event) => {
                  setSecretKey(event.target.value);
                  setSaved(false);
                }}
                placeholder={
                  config?.secret_configured
                    ? "Stored secret (leave blank to keep)"
                    : "Leave blank for EC2 instance role"
                }
                autoComplete="new-password"
              />
            </label>
          </div>

          <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
            <input
              type="checkbox"
              checked={forcePathStyle}
              onChange={(event) => {
                setForcePathStyle(event.target.checked);
                setSaved(false);
              }}
              className="h-4 w-4 rounded border-slate-300 text-emerald-600"
            />
            Force path-style requests (often needed for MinIO and S3-compatible endpoints)
          </label>

          <p className="text-xs text-slate-500 dark:text-slate-400">
            Effective credentials: <span className="font-medium">{credentialLabels[mode] ?? mode}</span>
            {config?.source === "ui" ? " · UI overrides active" : " · using .env defaults"}
          </p>

          {config?.errors && config.errors.length > 0 ? (
            <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-300">
              <p className="mb-1 font-medium">Configuration warnings</p>
              <ul className="list-disc space-y-0.5 pl-4">
                {config.errors.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {formError ? (
            <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 p-3 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              {formError}
            </div>
          ) : null}
          {notice ? (
            <div className="rounded-md border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
              {notice}
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={() => save.mutate()} disabled={save.isPending}>
              {save.isPending ? <Spinner /> : null}
              Save S3 settings
            </Button>
            <Button
              variant="outline"
              onClick={() => test.mutate()}
              disabled={test.isPending}
            >
              {test.isPending ? <Spinner /> : null}
              Test connection
            </Button>
            <Button
              variant="outline"
              onClick={() => clearKeys.mutate()}
              disabled={clearKeys.isPending || !config?.override_fields.some((field) => field.includes("key"))}
            >
              {clearKeys.isPending ? <Spinner /> : null}
              Clear UI keys
            </Button>
            <Button variant="ghost" onClick={() => setResetOpen(true)}>
              Reset to .env defaults
            </Button>
            {saved ? (
              <span className="inline-flex items-center gap-1 text-xs text-emerald-600 dark:text-emerald-400">
                <Check className="h-3.5 w-3.5" /> Saved
              </span>
            ) : null}
          </div>
        </div>
      </section>

      <section className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold">Mount status</h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              rclone reconciler service:{" "}
              {status.data?.manager_running ? (
                <span className="text-emerald-600 dark:text-emerald-400">running</span>
              ) : (
                <span className="text-amber-600 dark:text-amber-400">not detected</span>
              )}
            </p>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void status.refetch()}
            disabled={status.isFetching}
          >
            {status.isFetching ? <Spinner /> : <RefreshCw className="h-3.5 w-3.5" />}
            Refresh
          </Button>
        </div>
        {status.isError ? (
          <p className="text-xs text-red-600 dark:text-red-400">
            {status.error.message}
          </p>
        ) : !status.data?.mounts.length ? (
          <p className="text-xs text-slate-400">No workspaces to mount.</p>
        ) : (
          <div className="space-y-2">
            {status.data.mounts.map((mount) => (
              <div
                key={mount.workspace_id}
                className="rounded-md border border-slate-200 p-3 text-xs dark:border-slate-800"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-slate-800 dark:text-slate-100">
                    {mount.workspace_name || mount.workspace_id}
                  </span>
                  <span
                    className={
                      mount.state === "mounted"
                        ? "rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                        : mount.state === "error"
                          ? "rounded bg-red-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-red-700 dark:bg-red-950 dark:text-red-300"
                          : "rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                    }
                  >
                    {mount.mounted ? "mounted" : mount.state}
                  </span>
                </div>
                {mount.remote ? (
                  <p className="mt-1 break-all text-slate-500 dark:text-slate-400">
                    S3 path: {mount.remote}
                  </p>
                ) : null}
                {mount.error ? (
                  <p className="mt-1 break-words text-red-600 dark:text-red-400">
                    {mount.error}
                  </p>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </section>

      <ConfirmDialog
        open={resetOpen}
        title="Reset S3 settings"
        message="Remove UI overrides and return bucket, prefix, region, endpoint, and credential settings to `.env` defaults?"
        confirmLabel="Reset"
        busy={reset.isPending}
        error={formError}
        onCancel={() => setResetOpen(false)}
        onConfirm={() => reset.mutate()}
      />
    </div>
  );
}
