import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { HardDrive } from "lucide-react";
import { api } from "../lib/api";
import { formatBytes } from "../lib/format";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";
import { ConfirmDialog } from "./ConfirmDialog";

/** The first characters of the digest, enough to tell two builds of a tag apart. */
const shortDigest = (ref: string) => ref.split("@sha256:")[1]?.slice(0, 6) ?? "";

const shortName = (label: string) => label.replace(/^docker\.io\/(library\/)?/, "");

export function ToolImagesPanel() {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const images = useQuery({
    queryKey: ["tool-images"],
    queryFn: api.toolImages,
    refetchInterval: (query) =>
      query.state.data?.images.some((image) => image.download_status === "downloading")
        ? 5000
        : false,
  });
  const labels = new Map(images.data?.images.map((image) => [image.ref, image.label]));
  const removable = (images.data?.images ?? []).filter((image) => image.removable);

  const remove = useMutation({
    mutationFn: () => api.removeImages(removable.map((image) => image.ref)),
    onSuccess: async () => {
      setConfirming(false);
      await queryClient.invalidateQueries({ queryKey: ["tool-images"] });
    },
  });

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-1 flex items-center gap-2">
        <HardDrive className="h-4 w-4 text-slate-500" />
        <h2 className="text-sm font-semibold">Disk space</h2>
      </div>
      <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
        Each tool runs from a Docker image, a package with the software it needs. They
        are shared by everyone on this server and download on first use. One is unused
        when it is outside every user's catalogs, or belongs to an older tool version.
        Docker images can share data, so removing one may free less than its size.
      </p>
      {images.isPending ? (
        <Spinner />
      ) : images.isError ? (
        <p role="alert" className="text-xs text-red-600 dark:text-red-400">
          {images.error.message}
        </p>
      ) : (
        <>
          <ul className="divide-y divide-slate-100 text-xs dark:divide-slate-800">
            {images.data.images.map((image) => (
              <li key={image.ref} className="flex items-center gap-3 py-1.5">
                <span className="mono min-w-0 flex-1 truncate" title={image.ref}>
                  {shortName(image.label)}{" "}
                  <span className="ml-1 text-slate-400">{shortDigest(image.ref)}</span>
                </span>
                {image.removable ? (
                  <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-medium text-amber-700 dark:bg-amber-950 dark:text-amber-300">
                    Unused
                  </span>
                ) : null}
                <span
                  className="shrink-0 text-slate-500 dark:text-slate-400"
                  title={image.download_error || undefined}
                >
                  {image.downloaded
                    ? formatBytes(image.size_bytes ?? 0)
                    : image.download_status === "downloading"
                      ? "Downloading…"
                      : image.download_status === "failed"
                        ? "Download failed"
                        : "Not downloaded"}
                </span>
              </li>
            ))}
          </ul>
          {remove.data?.failed.length ? (
            <p role="alert" className="mt-2 text-xs text-red-600 dark:text-red-400">
              Could not remove{" "}
              {remove.data.failed
                .map((item) => `${shortName(labels.get(item.ref) ?? item.ref)} (${item.error})`)
                .join(", ")}
            </p>
          ) : null}
          {images.data.can_remove ? (
            <Button
              size="sm"
              variant="outline"
              className="mt-3"
              disabled={removable.length === 0}
              onClick={() => {
                remove.reset();
                setConfirming(true);
              }}
            >
              {removable.length
                ? `Remove unused Docker images (${removable.length})`
                : "No unused Docker images"}
            </Button>
          ) : null}
        </>
      )}
      <ConfirmDialog
        open={confirming}
        title="Remove unused Docker images"
        message={`Remove ${removable
          .map((image) => `${shortName(image.label)} (${formatBytes(image.size_bytes ?? 0)})`)
          .join(", ")}? They will download again if someone needs them.`}
        confirmLabel="Remove Docker images"
        busy={remove.isPending}
        error={remove.isError ? remove.error.message : null}
        onCancel={() => setConfirming(false)}
        onConfirm={() => remove.mutate()}
      />
    </section>
  );
}
