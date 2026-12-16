import { useState } from "react";
import { AlertTriangle, Download } from "lucide-react";
import { api } from "../lib/api";
import type { RunArtifact } from "../lib/types";
import { formatBytes } from "../lib/format";
import { canonicalPath } from "../lib/phase3";
import { Button } from "./ui/Button";
import { Modal } from "./ui/Modal";

interface ImagePreviewDialogProps {
  open: boolean;
  workspaceId: string;
  artifact: RunArtifact | null;
  onClose: () => void;
}

export function ImagePreviewDialog({
  open,
  workspaceId,
  artifact,
  onClose,
}: ImagePreviewDialogProps) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const imageUrl = artifact
    ? api.imagePreviewUrl(workspaceId, artifact.file_id)
    : "";
  const failed = Boolean(imageUrl) && failedUrl === imageUrl;
  const name = artifact ? artifact.path.split("/").pop() ?? artifact.path : "";

  return (
    <Modal
      open={open && Boolean(artifact)}
      title={artifact ? `Image preview — ${name}` : "Image preview"}
      onClose={onClose}
      size="screen"
      footer={
        <>
          {artifact ? (
            <Button
              variant="secondary"
              onClick={() => {
                const link = document.createElement("a");
                link.href = api.downloadUrl(workspaceId, artifact.file_id);
                link.download = name;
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
      {artifact ? (
        <div className="space-y-2">
          <p className="mono text-[11px] text-slate-500 dark:text-slate-400">
            {canonicalPath(artifact.path)} · {formatBytes(artifact.size_bytes)}
            {artifact.format ? ` · ${artifact.format}` : ""}
          </p>
          <div className="flex min-h-[240px] items-center justify-center overflow-auto rounded-md bg-slate-950 p-2">
            {failed ? (
              <div className="flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-950/40 p-3 text-xs text-amber-200">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>Image preview unavailable. Use Download to open the file.</span>
              </div>
            ) : (
              <img
                src={imageUrl}
                alt={canonicalPath(artifact.path)}
                onError={() => setFailedUrl(imageUrl)}
                className="max-h-[78vh] w-auto max-w-full object-contain"
              />
            )}
          </div>
        </div>
      ) : null}
    </Modal>
  );
}
