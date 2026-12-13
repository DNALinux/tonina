import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Download } from "lucide-react";
import { api } from "../lib/api";
import type { FileEntry } from "../lib/types";
import { formatBytes } from "../lib/format";
import { Button } from "./ui/Button";
import { Modal } from "./ui/Modal";
import { Spinner } from "./ui/Spinner";

interface PreviewDialogProps {
  open: boolean;
  workspaceId: string;
  file: FileEntry | null;
  onClose: () => void;
}

export function PreviewDialog({ open, workspaceId, file, onClose }: PreviewDialogProps) {
  const query = useQuery({
    queryKey: ["preview", workspaceId, file?.file_id],
    queryFn: () => api.preview(workspaceId, file!.file_id!),
    enabled: open && Boolean(file?.file_id),
  });

  const downloadUrl = file?.file_id ? api.downloadUrl(workspaceId, file.file_id) : "#";

  return (
    <Modal
      open={open}
      title={file ? `Preview — ${file.name}` : "Preview"}
      onClose={onClose}
      wide
      footer={
        <>
          {file ? (
            <Button
              variant="secondary"
              onClick={() => {
                const link = document.createElement("a");
                link.href = downloadUrl;
                link.download = file.name;
                link.click();
              }}
            >
              <Download className="h-4 w-4" /> Download
            </Button>
          ) : null}
          <Button variant="ghost" onClick={onClose}>
            Close
          </Button>
        </>
      }
    >
      {file ? (
        <div className="space-y-2">
          <p className="mono text-[11px] text-slate-500 dark:text-slate-400">
            {file.canonical_path} · {formatBytes(file.size_bytes)}
          </p>
          {query.isPending ? (
            <div className="flex h-32 items-center justify-center">
              <Spinner />
            </div>
          ) : query.isError ? (
            <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <div>
                <p className="font-medium">Preview unavailable</p>
                <p>{query.error.message}</p>
              </div>
            </div>
          ) : (
            <>
              <pre className="mono max-h-[60vh] overflow-auto whitespace-pre-wrap break-words rounded-md border border-slate-200 bg-slate-50 p-3 text-xs text-slate-800 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-200">
                {query.data.content || "(empty file)"}
              </pre>
              {query.data.truncated ? (
                <p className="text-[11px] text-amber-600 dark:text-amber-400">
                  Preview truncated to the first {formatBytes(query.data.content.length)}.
                </p>
              ) : null}
            </>
          )}
        </div>
      ) : null}
    </Modal>
  );
}
