import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Container, Layers, Pencil, Plus, Share2, SlidersHorizontal, Trash2, Upload } from "lucide-react";
import { api } from "../lib/api";
import type { Catalog } from "../lib/types";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";
import { CatalogEditor, type EditorInitial } from "./CatalogEditor";
import { ConfirmDialog } from "./ConfirmDialog";
import { SkillsToolsHelp } from "./SkillsToolsHelp";
import { ToolImagesPanel } from "./ToolImagesPanel";

const MAX_IMPORT_BYTES = 64 * 1024;
const actionButton =
  "inline-flex items-center gap-1.5 rounded px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-100 hover:text-slate-800 disabled:opacity-50 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-100";

async function readCatalogFile(file: File): Promise<unknown> {
  if (file.size > MAX_IMPORT_BYTES) {
    throw new Error("This file is too large to be a catalog.");
  }
  try {
    return JSON.parse(await file.text());
  } catch {
    throw new Error("This is not a Tonina catalog file.");
  }
}

export function CatalogsPanel() {
  const queryClient = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const [editing, setEditing] = useState<EditorInitial | null>(null);
  const [deleting, setDeleting] = useState<Catalog | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const overview = useQuery({ queryKey: ["catalogs"], queryFn: api.catalogs });

  const refresh = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["catalogs"] }),
      queryClient.invalidateQueries({ queryKey: ["tool-images"] }),
    ]);
  };
  const begin = () => {
    setNotice(null);
    setError(null);
  };
  const fail = (problem: Error) => setError(problem.message);

  const select = useMutation({
    mutationFn: ({ everything, selected }: { everything: boolean; selected: string[] }) =>
      api.selectCatalogs(everything, selected),
    onMutate: begin,
    onSuccess: refresh,
    onError: fail,
  });
  const importFile = useMutation({
    mutationFn: async (file: File) => api.importCatalog(await readCatalogFile(file)),
    onMutate: begin,
    onSuccess: async ({ name, missing }) => {
      const absent = [...missing.skills, ...missing.tools];
      setNotice(
        `Imported “${name}”. Tick it to turn it on.` +
          (absent.length ? ` Skipped, not on this server: ${absent.join(", ")}.` : ""),
      );
      await refresh();
    },
    onError: fail,
  });
  const download = useMutation({
    mutationFn: (catalog: Catalog) => api.downloadCatalogImages(catalog.key),
    onMutate: begin,
    onSuccess: async ({ queued }, catalog) => {
      setNotice(
        queued.length
          ? `Downloading ${queued.length} Docker image(s) for “${catalog.name}”. Progress is under Disk space.`
          : `Every Docker image for “${catalog.name}” is already on this server.`,
      );
      await queryClient.invalidateQueries({ queryKey: ["tool-images"] });
    },
    onError: fail,
  });
  const remove = useMutation({
    mutationFn: (catalog: Catalog) => api.deleteCatalog(catalog.key),
    onSuccess: async () => {
      setDeleting(null);
      await refresh();
    },
  });

  if (overview.isPending) {
    return (
      <div className="flex h-32 items-center justify-center">
        <Spinner />
      </div>
    );
  }
  if (overview.isError) {
    return (
      <p role="alert" className="text-sm text-red-600 dark:text-red-400">
        {overview.error.message}
      </p>
    );
  }

  const { everything, selected, core, catalogs } = overview.data;

  const toggle = (key: string) => {
    const next = everything
      ? [key]
      : selected.includes(key)
        ? selected.filter((item) => item !== key)
        : [...selected, key];
    select.mutate({ everything: false, selected: next });
  };

  return (
    <div className="space-y-5">
      <section className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-1 flex flex-wrap items-center gap-2">
          <Layers className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
          <h2 className="text-sm font-semibold">Catalogs</h2>
          {select.isPending ? <Spinner className="h-3.5 w-3.5" /> : null}
          <div className="ml-auto flex gap-2">
            <Button
              size="sm"
              variant="outline"
              onClick={() => fileInput.current?.click()}
              disabled={importFile.isPending}
            >
              <Upload className="h-3.5 w-3.5" />
              Import from file
            </Button>
            <Button
              size="sm"
              onClick={() =>
                setEditing({ name: "", description: "", skills: [], tools: [] })
              }
            >
              <Plus className="h-3.5 w-3.5" />
              New catalog
            </Button>
          </div>
          <input
            ref={fileInput}
            type="file"
            accept=".json,application/json"
            aria-label="Import catalog file"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) importFile.mutate(file);
            }}
          />
        </div>
        <p className="mb-2 text-xs text-slate-500 dark:text-slate-400">
          Choose what the assistant works with. Fewer skills make it easier for it to
          pick the right one. This applies to all your workspaces and to your next
          message.
        </p>
        <div className="mb-4">
          <SkillsToolsHelp />
        </div>

        <label className="flex items-start gap-3 rounded-md border border-slate-200 p-3 dark:border-slate-800">
          <input
            type="checkbox"
            aria-label="Everything"
            checked={everything}
            disabled={everything || select.isPending}
            onChange={() => select.mutate({ everything: true, selected: [] })}
            className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300 text-emerald-600"
          />
          <span className="text-xs">
            <span className="block font-medium">Everything</span>
            <span className="text-slate-500 dark:text-slate-400">
              All skills and tools on this server.
            </span>
          </span>
        </label>

        <ul className="mt-2 space-y-2">
          {catalogs.map((catalog) => (
            <li
              key={catalog.key}
              className="rounded-md border border-slate-200 p-3 dark:border-slate-800"
            >
              <label className="flex items-start gap-3">
                <input
                  type="checkbox"
                  aria-label={catalog.name}
                  checked={!everything && selected.includes(catalog.key)}
                  disabled={select.isPending}
                  onChange={() => toggle(catalog.key)}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300 text-emerald-600"
                />
                <span className="min-w-0 text-xs">
                  <span className="font-medium">{catalog.name}</span>
                  <span className="ml-2 text-[10px] text-slate-400">
                    {catalog.builtin ? "Built-in" : "Yours"} · {catalog.skills.length} skills
                    · {catalog.tools.length} tools
                  </span>
                  <span className="block text-slate-500 dark:text-slate-400">
                    {catalog.description}
                  </span>
                </span>
              </label>
              <div className="mt-2 flex flex-wrap gap-1 pl-6">
                {catalog.builtin ? null : (
                  <button
                    type="button"
                    className={actionButton}
                    aria-label={`Edit ${catalog.name}`}
                    onClick={() => setEditing(catalog)}
                  >
                    <Pencil className="h-3.5 w-3.5" />
                    Edit
                  </button>
                )}
                <button
                  type="button"
                  className={actionButton}
                  title="Start a new catalog of your own from this one"
                  aria-label={`Customize a copy of ${catalog.name}`}
                  onClick={() =>
                    setEditing({
                      copyOf: catalog.name,
                      name: `${catalog.name} copy`.slice(0, 80),
                      description: catalog.description,
                      skills: catalog.skills,
                      tools: catalog.tools,
                    })
                  }
                >
                  <SlidersHorizontal className="h-3.5 w-3.5" />
                  Customize a copy
                </button>
                <a
                  className={actionButton}
                  title="Save this catalog as a file to share it"
                  aria-label={`Export ${catalog.name} to a file`}
                  href={api.catalogExportUrl(catalog.key)}
                  download
                >
                  <Share2 className="h-3.5 w-3.5" />
                  Export to file
                </a>
                <button
                  type="button"
                  className={actionButton}
                  title="Download the software its tools need to this server now, instead of on first use"
                  aria-label={`Download Docker images for ${catalog.name}`}
                  disabled={download.isPending}
                  onClick={() => download.mutate(catalog)}
                >
                  <Container className="h-3.5 w-3.5" />
                  Download Docker images
                </button>
                {catalog.builtin ? null : (
                  <button
                    type="button"
                    className={actionButton}
                    aria-label={`Delete ${catalog.name}`}
                    onClick={() => {
                      remove.reset();
                      setDeleting(catalog);
                    }}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Delete
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-[11px] text-slate-500 dark:text-slate-400">
          Always on: {core.description.replace(/ Always on\.$/, "")}
        </p>
        {!everything && selected.length === 0 ? (
          <p className="mt-2 text-xs text-amber-700 dark:text-amber-300">
            No catalog is on. The assistant has only what is always on, and no tools to
            run analyses.
          </p>
        ) : null}
        {error ? (
          <p role="alert" className="mt-3 text-xs text-red-600 dark:text-red-400">
            {error}
          </p>
        ) : null}
        {notice ? (
          <p role="status" className="mt-3 text-xs text-emerald-700 dark:text-emerald-300">
            {notice}
          </p>
        ) : null}
      </section>

      <ToolImagesPanel />

      {editing ? (
        <CatalogEditor
          initial={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            void refresh();
          }}
        />
      ) : null}
      <ConfirmDialog
        open={deleting !== null}
        title="Delete catalog"
        message={`Delete “${deleting?.name}”? Its skills and tools stay on the server.`}
        confirmLabel="Delete catalog"
        busy={remove.isPending}
        error={remove.isError ? remove.error.message : null}
        onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />
    </div>
  );
}
