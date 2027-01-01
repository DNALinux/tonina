import { useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  ChevronDown,
  Download,
  FileArchive,
  FileCode,
  FileText,
} from "lucide-react";
import { api } from "../lib/api";
import { errorMessage } from "../lib/format";
import { cn } from "../lib/cn";
import { Spinner } from "./ui/Spinner";

const EXPORT_FORMATS = [
  {
    id: "pdf",
    label: "PDF (full)",
    description: "With the scripts that some tools run",
    icon: FileText,
  },
  {
    id: "pdf-short",
    label: "PDF (short)",
    description: "The same, without those scripts",
    icon: FileText,
  },
  {
    id: "markdown",
    label: "Markdown (text only)",
    description: "The figures are listed, without the images",
    icon: FileCode,
  },
  {
    id: "markdown-zip",
    label: "Markdown (text + images)",
    description: "Zip file, with the images in a folder",
    icon: FileArchive,
  },
] as const;

type ExportFormatId = (typeof EXPORT_FORMATS)[number]["id"];

interface ExportMenuProps {
  workspaceId: string;
  conversationId: string | null;
  disabled?: boolean;
}

export function ExportMenu({
  workspaceId,
  conversationId,
  disabled = false,
}: ExportMenuProps) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const download = useMutation({
    mutationFn: (format: ExportFormatId) => {
      if (!conversationId) throw new Error("No conversation selected.");
      return api.exportConversation(workspaceId, conversationId, format);
    },
    onSuccess: ({ blob, filename }) => {
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setOpen(false);
    },
  });

  const unavailable = !conversationId || disabled;

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => {
          if (download.isError) download.reset();
          setOpen((value) => !value);
        }}
        disabled={unavailable || download.isPending}
        aria-label="Export conversation"
        aria-haspopup="menu"
        aria-expanded={open}
        title={
          !conversationId
            ? "No conversation selected"
            : disabled
              ? "Wait for the current response to finish"
              : "Export conversation"
        }
        className="inline-flex h-8 items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 text-xs text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
      >
        {download.isPending ? (
          <Spinner className="h-3.5 w-3.5" />
        ) : (
          <Download className="h-3.5 w-3.5" />
        )}
        <span>Export</span>
        <ChevronDown className="h-3.5 w-3.5 text-slate-400" />
      </button>

      {open ? (
        <div
          role="menu"
          aria-label="Export conversation"
          className="absolute right-0 top-10 z-50 w-64 max-w-[calc(100vw-2rem)] overflow-hidden rounded-lg border border-slate-200 bg-white shadow-xl dark:border-slate-700 dark:bg-slate-900"
        >
          <p className="px-3 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
            Export current conversation
          </p>
          <div className="space-y-0.5 p-1">
            {EXPORT_FORMATS.map((format) => {
              const Icon = format.icon;
              return (
                <button
                  key={format.id}
                  type="button"
                  role="menuitem"
                  onClick={() => download.mutate(format.id)}
                  disabled={download.isPending}
                  className={cn(
                    "flex w-full items-start gap-2 rounded-md px-2 py-2 text-left text-xs hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-60 dark:hover:bg-slate-800",
                  )}
                >
                  <Icon className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
                  <span className="min-w-0">
                    <span className="block font-medium text-slate-800 dark:text-slate-100">
                      {format.label}
                    </span>
                    <span className="block text-[10px] text-slate-500 dark:text-slate-400">
                      {format.description}
                    </span>
                  </span>
                </button>
              );
            })}
          </div>
          {download.isError ? (
            <p
              role="alert"
              className="border-t border-red-200 bg-red-50 px-3 py-2 text-[11px] text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
            >
              {errorMessage(download.error)}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
