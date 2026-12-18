import type { RunStatus, RunStep } from "./types";

const IMAGE_EXTENSIONS = new Set(["png", "jpg", "jpeg"]);

const LABELS: Record<string, string> = {
  queued: "Queued",
  claimed: "Claimed",
  pulling: "Pulling image",
  running: "Running",
  validating: "Validating outputs",
  completed: "Completed",
  completed_with_warnings: "Completed with warnings",
  failed: "Failed",
  cancelled: "Cancelled",
  interrupted: "Interrupted",
  skipped: "Skipped",
  proposed: "Awaiting approval",
  approved: "Approved",
  rejected: "Rejected",
};

export function statusLabel(status: string): string {
  return LABELS[status] ?? status;
}

export function isRunActive(status: RunStatus | string): boolean {
  return ["queued", "running", "validating", "claimed", "pulling"].includes(status);
}

export function runStatusTone(status: string): string {
  if (status === "completed") {
    return "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300";
  }
  if (status === "completed_with_warnings") {
    return "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300";
  }
  if (status === "failed") {
    return "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300";
  }
  if (["cancelled", "interrupted", "skipped"].includes(status)) {
    return "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-300";
  }
  if (["running", "validating", "pulling", "claimed"].includes(status)) {
    return "bg-sky-100 text-sky-700 dark:bg-sky-950 dark:text-sky-300";
  }
  return "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300";
}

export function canonicalPath(relative: string): string {
  return relative ? `/workspace/${relative}` : "/workspace";
}

export function validationSummary(step: RunStep): string {
  const checks = step.validation?.checks ?? [];
  if (checks.length === 0) return "No validation record";
  const failed = checks.filter((check) => !check.ok).length;
  return failed === 0
    ? `${checks.length} check${checks.length === 1 ? "" : "s"} passed`
    : `${failed} of ${checks.length} checks failed`;
}

export function formatParameters(parameters: Record<string, unknown>): string {
  const entries = Object.entries(parameters ?? {});
  if (entries.length === 0) return "defaults";
  return entries.map(([key, value]) => `${key}=${JSON.stringify(value)}`).join(", ");
}

const SAFE_COMMAND_ARG = /^[A-Za-z0-9_./:=+,@%-]+$/;

export function formatCommand(command: string[] | undefined): string {
  if (!command || command.length === 0) return "";
  return command
    .map((arg) => {
      if (arg && SAFE_COMMAND_ARG.test(arg)) return arg;
      return `'${arg.replace(/'/g, "'\\''")}'`;
    })
    .join(" ");
}

export function isImageArtifact(path: string, format?: string): boolean {
  const extension = path.split(".").pop()?.toLowerCase() ?? "";
  const declaredFormat = (format ?? "").toLowerCase();
  return IMAGE_EXTENSIONS.has(extension) || IMAGE_EXTENSIONS.has(declaredFormat);
}
