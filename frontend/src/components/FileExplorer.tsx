import { useEffect, useRef, useState } from "react";
import type {
  ChangeEvent,
  DragEvent,
  FormEvent,
  MouseEvent as ReactMouseEvent,
  ReactNode,
} from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ChevronRight,
  Cloud,
  Copy,
  Download,
  Eye,
  FileText,
  FolderOpen,
  MoreHorizontal,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import type { FileEntry } from "../lib/types";
import { errorMessage, formatBytes, joinPath } from "../lib/format";
import { cn } from "../lib/cn";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { Spinner } from "./ui/Spinner";
import { InputDialog } from "./InputDialog";
import { ConfirmDialog } from "./ConfirmDialog";
import { PreviewDialog } from "./PreviewDialog";

interface MenuState {
  x: number;
  y: number;
  entry: FileEntry;
}

interface UploadState {
  done: number;
  total: number;
  percent: number;
}

function MenuItem({
  icon,
  label,
  onClick,
  danger,
}: {
  icon: ReactNode;
  label: string;
  onClick: () => void;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs hover:bg-slate-100 dark:hover:bg-slate-800",
        danger
          ? "text-red-600 dark:text-red-400"
          : "text-slate-700 dark:text-slate-200",
      )}
    >
      {icon}
      {label}
    </button>
  );
}

function isS3Entry(entry: FileEntry): boolean {
  return (
    entry.source === "s3" ||
    entry.path === "s3" ||
    entry.path.startsWith("s3/")
  );
}

export function FileExplorer({ workspaceId }: { workspaceId: string }) {
  const queryClient = useQueryClient();
  const [path, setPath] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [selected, setSelected] = useState<FileEntry | null>(null);
  const [previewTarget, setPreviewTarget] = useState<FileEntry | null>(null);
  const [renameTarget, setRenameTarget] = useState<FileEntry | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<FileEntry | null>(null);
  const [newFolderOpen, setNewFolderOpen] = useState(false);
  const [menu, setMenu] = useState<MenuState | null>(null);
  const [dialogBusy, setDialogBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [upload, setUpload] = useState<UploadState | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setPath("");
    setSearchInput("");
    setSearchQuery("");
    setSelected(null);
    setMenu(null);
    setError(null);
  }, [workspaceId]);

  const listing = useQuery({
    queryKey: ["files", workspaceId, path],
    queryFn: () => api.listFiles(workspaceId, path),
    enabled: !searchQuery,
  });

  const searchResults = useQuery({
    queryKey: ["search", workspaceId, searchQuery],
    queryFn: () => api.search(workspaceId, searchQuery),
    enabled: searchQuery.length > 0,
  });

  const s3Status = useQuery({
    queryKey: ["s3-status"],
    queryFn: api.s3Status,
    refetchInterval: 10000,
  });

  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    window.addEventListener("click", close);
    window.addEventListener("scroll", close, true);
    return () => {
      window.removeEventListener("click", close);
      window.removeEventListener("scroll", close, true);
    };
  }, [menu]);

  const entries = searchQuery ? (searchResults.data ?? []) : (listing.data?.entries ?? []);
  const loading = searchQuery ? searchResults.isPending : listing.isPending;
  const queryError = searchQuery ? searchResults.error : listing.error;
  const s3Enabled = Boolean(s3Status.data?.config.enabled);
  const s3Mount = s3Status.data?.mounts.find(
    (mount) => mount.workspace_id === workspaceId,
  );
  const s3Problem =
    s3Enabled && s3Mount && !s3Mount.mounted && s3Mount.state !== "mounted"
      ? s3Mount
      : null;

  const segments = path.split("/").filter(Boolean);
  const crumbs = [
    { name: "/workspace", path: "" },
    ...segments.map((segment, index) => ({
      name: segment,
      path: segments.slice(0, index + 1).join("/"),
    })),
  ];

  async function invalidate() {
    await queryClient.invalidateQueries({ queryKey: ["files", workspaceId, path] });
    await queryClient.invalidateQueries({ queryKey: ["workspaces"] });
  }

  function navigate(nextPath: string) {
    setPath(nextPath);
    setSelected(null);
    setSearchQuery("");
    setSearchInput("");
    setError(null);
  }

  async function handleFiles(fileList: FileList | File[]) {
    const files = Array.from(fileList);
    if (files.length === 0) return;
    setError(null);
    setNotice(null);
    setUpload({ done: 0, total: files.length, percent: 0 });
    try {
      for (let index = 0; index < files.length; index += 1) {
        await api.uploadFile(workspaceId, path, files[index], (fraction) =>
          setUpload({ done: index, total: files.length, percent: fraction }),
        );
      }
      await invalidate();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setUpload(null);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  function handleFileInput(event: ChangeEvent<HTMLInputElement>) {
    if (event.target.files) void handleFiles(event.target.files);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    if (event.dataTransfer.files.length > 0) void handleFiles(event.dataTransfer.files);
  }

  function openMenu(event: ReactMouseEvent, entry: FileEntry) {
    event.preventDefault();
    event.stopPropagation();
    setSelected(entry);
    setMenu({
      x: Math.min(event.clientX, window.innerWidth - 220),
      y: Math.min(event.clientY, window.innerHeight - 280),
      entry,
    });
  }

  function openMenuFromButton(event: ReactMouseEvent<HTMLButtonElement>, entry: FileEntry) {
    event.preventDefault();
    event.stopPropagation();
    const rect = event.currentTarget.getBoundingClientRect();
    setSelected(entry);
    setMenu({
      x: Math.min(rect.right - 208, window.innerWidth - 220),
      y: Math.min(rect.bottom + 4, window.innerHeight - 280),
      entry,
    });
  }

  function download(entry: FileEntry) {
    if (!entry.file_id) return;
    const link = document.createElement("a");
    link.href = api.downloadUrl(workspaceId, entry.file_id);
    link.download = entry.name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setMenu(null);
  }

  function downloadDirectory(entry: FileEntry) {
    const link = document.createElement("a");
    link.href = api.downloadDirUrl(workspaceId, entry.path);
    link.download = `${entry.name}.zip`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setMenu(null);
  }

  async function copyPath(entry: FileEntry) {
    try {
      await navigator.clipboard.writeText(entry.canonical_path);
      setNotice(`Copied ${entry.canonical_path}`);
    } catch {
      setNotice("Could not copy to the clipboard.");
    }
    setMenu(null);
  }

  async function submitNewFolder(name: string) {
    setDialogBusy(true);
    setError(null);
    try {
      await api.mkdir(workspaceId, joinPath(path, name));
      await invalidate();
      setNewFolderOpen(false);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setDialogBusy(false);
    }
  }

  async function submitRename(name: string) {
    if (!renameTarget?.file_id) return;
    setDialogBusy(true);
    setError(null);
    try {
      await api.renameFile(workspaceId, renameTarget.file_id, name);
      await invalidate();
      setRenameTarget(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setDialogBusy(false);
    }
  }

  async function submitDelete() {
    if (!deleteTarget) return;
    setDialogBusy(true);
    setError(null);
    try {
      if (deleteTarget.kind === "dir") {
        await api.deleteDirectory(workspaceId, deleteTarget.path);
      } else if (deleteTarget.file_id) {
        await api.deleteFile(workspaceId, deleteTarget.file_id);
      }
      await invalidate();
      if (selected?.path === deleteTarget.path) setSelected(null);
      setDeleteTarget(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setDialogBusy(false);
    }
  }

  function handleSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSearchQuery(searchInput.trim());
    setSelected(null);
  }

  function clearSearch() {
    setSearchInput("");
    setSearchQuery("");
  }

  return (
    <div
      className="flex h-full flex-col"
      onDragOver={(event) => event.preventDefault()}
      onDrop={handleDrop}
    >
      <div className="border-b border-slate-200 px-3 py-2 dark:border-slate-800">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Project data
          </h2>
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7"
            onClick={() => {
              void queryClient.invalidateQueries({ queryKey: ["files", workspaceId, path] });
            }}
            aria-label="Refresh"
            title="Refresh"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </Button>
        </div>

        <div className="flex items-center gap-1.5">
          <input
            ref={fileInput}
            type="file"
            multiple
            className="hidden"
            onChange={handleFileInput}
          />
          <Button
            size="sm"
            variant="secondary"
            onClick={() => fileInput.current?.click()}
            disabled={Boolean(upload)}
          >
            <Upload className="h-3.5 w-3.5" /> Upload
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setError(null);
              setNewFolderOpen(true);
            }}
          >
            <Plus className="h-3.5 w-3.5" /> Folder
          </Button>
        </div>

        <form onSubmit={handleSearch} className="mt-2 flex items-center gap-1.5">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <Input
              value={searchInput}
              onChange={(event) => setSearchInput(event.target.value)}
              placeholder="Search files"
              className="h-8 pl-7 text-xs"
              aria-label="Search files"
            />
          </div>
          {searchQuery ? (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="h-8 w-8"
              onClick={clearSearch}
              aria-label="Clear search"
            >
              <X className="h-3.5 w-3.5" />
            </Button>
          ) : null}
        </form>
      </div>

      {upload ? (
        <div className="border-b border-slate-200 px-3 py-2 text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">
          Uploading {upload.done + 1}/{upload.total}…
          <div className="mt-1 h-1 overflow-hidden rounded bg-slate-200 dark:bg-slate-800">
            <div
              className="h-full bg-emerald-500 transition-all"
              style={{ width: `${Math.round(upload.percent * 100)}%` }}
            />
          </div>
        </div>
      ) : null}

      {error ? (
        <div className="mx-3 mt-2 flex items-start gap-2 rounded border border-red-200 bg-red-50 p-2 text-[11px] text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span className="flex-1">{error}</span>
          <button type="button" onClick={() => setError(null)} aria-label="Dismiss error">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {s3Problem ? (
        <div className="mx-3 mt-2 flex items-start gap-2 rounded border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-300">
          <Cloud className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span className="flex-1">
            S3 storage is {s3Problem.state}
            {s3Problem.error ? `: ${s3Problem.error}` : " and not mounted yet."}
          </span>
        </div>
      ) : null}

      {notice ? (
        <div className="mx-3 mt-2 flex items-center justify-between rounded border border-emerald-200 bg-emerald-50 p-2 text-[11px] text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss notice">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {!searchQuery ? (
        <nav
          aria-label="Breadcrumb"
          className="flex flex-wrap items-center gap-0.5 border-b border-slate-200 px-3 py-1.5 text-[11px] dark:border-slate-800"
        >
          {crumbs.map((crumb, index) => (
            <span key={crumb.path || "root"} className="flex items-center gap-0.5">
              {index > 0 ? <ChevronRight className="h-3 w-3 text-slate-400" /> : null}
              <button
                type="button"
                onClick={() => navigate(crumb.path)}
                className={cn(
                  "rounded px-1 py-0.5 hover:bg-slate-100 dark:hover:bg-slate-800",
                  index === crumbs.length - 1
                    ? "font-medium text-slate-800 dark:text-slate-100"
                    : "text-slate-500 dark:text-slate-400",
                )}
              >
                {crumb.name}
              </button>
            </span>
          ))}
        </nav>
      ) : (
        <div className="border-b border-slate-200 px-3 py-1.5 text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">
          Search results for “{searchQuery}”
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto py-1">
        {loading ? (
          <div className="flex h-24 items-center justify-center">
            <Spinner />
          </div>
        ) : queryError ? (
          <p className="px-3 py-4 text-xs text-red-600 dark:text-red-400">
            {queryError.message}
          </p>
        ) : entries.length === 0 ? (
          <p className="px-3 py-6 text-center text-xs text-slate-400">
            {searchQuery ? "No matching files." : "This directory is empty."}
          </p>
        ) : (
          entries.map((entry) => (
            <div
              key={`${entry.kind}-${entry.path}`}
              role="button"
              tabIndex={0}
              onClick={() => setSelected(entry)}
              onDoubleClick={() => {
                if (entry.kind === "dir") {
                  navigate(entry.path);
                } else {
                  setPreviewTarget(entry);
                }
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  if (entry.kind === "dir") {
                    navigate(entry.path);
                  } else {
                    setPreviewTarget(entry);
                  }
                }
              }}
              onContextMenu={(event) => openMenu(event, entry)}
              className={cn(
                "group flex cursor-default items-center gap-2 px-3 py-1.5 text-xs outline-none",
                selected?.path === entry.path && selected?.kind === entry.kind
                  ? "bg-emerald-500/10"
                  : "hover:bg-slate-100 dark:hover:bg-slate-800/70",
              )}
            >
              {entry.kind === "dir" ? (
                isS3Entry(entry) ? (
                  <Cloud className="h-4 w-4 shrink-0 text-sky-500" />
                ) : (
                  <FolderOpen className="h-4 w-4 shrink-0 text-amber-500" />
                )
              ) : (
                <FileText className="h-4 w-4 shrink-0 text-slate-400" />
              )}
              <span className="min-w-0 flex-1 truncate text-slate-700 dark:text-slate-200">
                {entry.name}
              </span>
              {isS3Entry(entry) ? (
                <span className="shrink-0 rounded bg-sky-100 px-1 py-0.5 text-[9px] font-medium uppercase text-sky-700 dark:bg-sky-950 dark:text-sky-300">
                  S3
                </span>
              ) : null}
              {entry.lifecycle === "missing" ? (
                <span className="rounded bg-red-100 px-1 py-0.5 text-[9px] font-medium uppercase text-red-700 dark:bg-red-950 dark:text-red-300">
                  missing
                </span>
              ) : null}
              <span className="shrink-0 text-[10px] tabular-nums text-slate-400">
                {entry.kind === "file" ? formatBytes(entry.size_bytes) : ""}
              </span>
              <button
                type="button"
                onClick={(event) => openMenuFromButton(event, entry)}
                className="shrink-0 rounded p-0.5 text-slate-400 opacity-0 hover:bg-slate-200 group-hover:opacity-100 dark:hover:bg-slate-700"
                aria-label={`Actions for ${entry.name}`}
              >
                <MoreHorizontal className="h-3.5 w-3.5" />
              </button>
            </div>
          ))
        )}
      </div>

      {menu ? (
        <div
          className="fixed z-50 w-52 overflow-hidden rounded-md border border-slate-200 bg-white py-1 shadow-xl dark:border-slate-700 dark:bg-slate-900"
          style={{ left: menu.x, top: menu.y }}
          onMouseDown={(event) => event.stopPropagation()}
        >
          {menu.entry.kind === "dir" ? (
            <>
              <MenuItem
                icon={<FolderOpen className="h-3.5 w-3.5" />}
                label="Open"
                onClick={() => {
                  navigate(menu.entry.path);
                  setMenu(null);
                }}
              />
              <MenuItem
                icon={<Download className="h-3.5 w-3.5" />}
                label="Download"
                onClick={() => downloadDirectory(menu.entry)}
              />
            </>
          ) : (
            <>
              <MenuItem
                icon={<Eye className="h-3.5 w-3.5" />}
                label="Preview"
                onClick={() => {
                  setPreviewTarget(menu.entry);
                  setMenu(null);
                }}
              />
              <MenuItem
                icon={<Download className="h-3.5 w-3.5" />}
                label="Download"
                onClick={() => download(menu.entry)}
              />
              <MenuItem
                icon={<Pencil className="h-3.5 w-3.5" />}
                label="Rename"
                onClick={() => {
                  setRenameTarget(menu.entry);
                  setMenu(null);
                }}
              />
            </>
          )}
          <MenuItem
            icon={<Copy className="h-3.5 w-3.5" />}
            label="Copy canonical path"
            onClick={() => void copyPath(menu.entry)}
          />
          <div className="my-1 h-px bg-slate-200 dark:bg-slate-800" />
          <MenuItem
            icon={<Trash2 className="h-3.5 w-3.5" />}
            label="Delete"
            danger
            onClick={() => {
              setDeleteTarget(menu.entry);
              setMenu(null);
            }}
          />
        </div>
      ) : null}

      <InputDialog
        open={newFolderOpen}
        title="New folder"
        label="Folder name"
        confirmLabel="Create"
        busy={dialogBusy}
        error={error}
        onCancel={() => setNewFolderOpen(false)}
        onSubmit={(name) => void submitNewFolder(name)}
      />

      <InputDialog
        open={Boolean(renameTarget)}
        title="Rename file"
        label="New name"
        initialValue={renameTarget?.name ?? ""}
        confirmLabel="Rename"
        busy={dialogBusy}
        error={error}
        onCancel={() => setRenameTarget(null)}
        onSubmit={(name) => void submitRename(name)}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title={deleteTarget?.kind === "dir" ? "Delete folder" : "Delete file"}
        message={
          deleteTarget?.kind === "dir"
            ? `Delete “${deleteTarget.name}” and all of its contents? This cannot be undone.`
            : `Delete “${deleteTarget?.name}”? This cannot be undone.`
        }
        confirmLabel="Delete"
        busy={dialogBusy}
        error={error}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void submitDelete()}
      />

      <PreviewDialog
        open={Boolean(previewTarget)}
        workspaceId={workspaceId}
        file={previewTarget}
        onClose={() => setPreviewTarget(null)}
      />
    </div>
  );
}
