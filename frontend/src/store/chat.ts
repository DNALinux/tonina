import { create } from "zustand";
import { persist } from "zustand/middleware";

interface ChatState {
  currentByWorkspace: Record<string, string | null>;
  setCurrentConversation: (workspaceId: string, conversationId: string | null) => void;
}

export const useChatStore = create<ChatState>()(
  persist(
    (set) => ({
      currentByWorkspace: {},
      setCurrentConversation: (workspaceId, conversationId) =>
        set((state) => ({
          currentByWorkspace: {
            ...state.currentByWorkspace,
            [workspaceId]: conversationId,
          },
        })),
    }),
    { name: "dnalinux.chat" },
  ),
);
