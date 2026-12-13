import { create } from "zustand";
import { persist } from "zustand/middleware";

interface WorkspaceState {
  currentId: string | null;
  setCurrentId: (id: string | null) => void;
}

export const useWorkspaceStore = create<WorkspaceState>()(
  persist(
    (set) => ({
      currentId: null,
      setCurrentId: (currentId) => set({ currentId }),
    }),
    { name: "dnalinux.workspace" },
  ),
);
