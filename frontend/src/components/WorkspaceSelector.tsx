import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { api } from "../lib/api";
import { errorMessage } from "../lib/format";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { Button } from "./ui/Button";
import { InputDialog } from "./InputDialog";

export function WorkspaceSelector() {
  const queryClient = useQueryClient();
  const { workspaces, current, setCurrentId } = useCurrentWorkspace();
  const [createOpen, setCreateOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const createWorkspace = useMutation({
    mutationFn: (name: string) => api.createWorkspace(name),
    onSuccess: async (workspace) => {
      await queryClient.invalidateQueries({ queryKey: ["workspaces"] });
      setCurrentId(workspace.id);
      setCreateOpen(false);
      setError(null);
    },
    onError: (err) => setError(errorMessage(err)),
  });

  return (
    <div className="flex items-center gap-2">
      <select
        aria-label="Current workspace"
        value={current?.id ?? ""}
        onChange={(event) => setCurrentId(event.target.value || null)}
        className="h-9 max-w-[220px] rounded-md border border-slate-300 bg-white px-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
      >
        {workspaces.length === 0 ? <option value="">No workspaces</option> : null}
        {workspaces.map((workspace) => (
          <option key={workspace.id} value={workspace.id}>
            {workspace.name}
            {workspace.is_default ? " (default)" : ""}
          </option>
        ))}
      </select>
      <Button
        variant="outline"
        size="icon"
        onClick={() => {
          setError(null);
          setCreateOpen(true);
        }}
        aria-label="New workspace"
        title="New workspace"
      >
        <Plus className="h-4 w-4" />
      </Button>

      <InputDialog
        open={createOpen}
        title="New workspace"
        label="Workspace name"
        confirmLabel="Create"
        busy={createWorkspace.isPending}
        error={error}
        onCancel={() => setCreateOpen(false)}
        onSubmit={(name) => createWorkspace.mutate(name)}
      />
    </div>
  );
}
