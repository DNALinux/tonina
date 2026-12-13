import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useChatStore } from "../store/chat";

export function useConversations(workspaceId: string | null) {
  return useQuery({
    queryKey: ["conversations", workspaceId, ""],
    queryFn: () => api.listConversations(workspaceId!),
    enabled: Boolean(workspaceId),
  });
}

export function useCurrentConversation(workspaceId: string | null) {
  const query = useConversations(workspaceId);
  const currentId = useChatStore((state) =>
    workspaceId ? state.currentByWorkspace[workspaceId] ?? null : null,
  );
  const setCurrentConversation = useChatStore(
    (state) => state.setCurrentConversation,
  );
  const conversations = query.data ?? [];
  const current = conversations.find((item) => item.id === currentId) ?? null;

  useEffect(() => {
    if (!workspaceId || !query.data) return;
    if (query.data.length === 0) {
      if (currentId !== null) setCurrentConversation(workspaceId, null);
      return;
    }
    if (!currentId || !query.data.some((item) => item.id === currentId)) {
      setCurrentConversation(workspaceId, query.data[0].id);
    }
  }, [workspaceId, currentId, query.data, setCurrentConversation]);

  const select = (conversationId: string | null) => {
    if (workspaceId) setCurrentConversation(workspaceId, conversationId);
  };

  return { ...query, conversations, current, currentId, select };
}
