import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useWorkspaceStore } from "../store/workspace";

export function useWorkspaces() {
  return useQuery({ queryKey: ["workspaces"], queryFn: api.listWorkspaces });
}

export function useCurrentWorkspace() {
  const query = useWorkspaces();
  const currentId = useWorkspaceStore((state) => state.currentId);
  const setCurrentId = useWorkspaceStore((state) => state.setCurrentId);
  const workspaces = query.data ?? [];

  const current =
    workspaces.find((workspace) => workspace.id === currentId) ??
    workspaces.find((workspace) => workspace.is_default) ??
    workspaces[0] ??
    null;

  useEffect(() => {
    if (current && current.id !== currentId) {
      setCurrentId(current.id);
    }
  }, [current, currentId, setCurrentId]);

  return { ...query, workspaces, current, setCurrentId };
}
