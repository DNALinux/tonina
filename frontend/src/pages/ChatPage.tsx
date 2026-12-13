import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { Spinner } from "../components/ui/Spinner";
import { ConversationList } from "../components/ConversationList";
import { ChatPanel } from "../components/ChatPanel";
import { CreateWorkspaceCard } from "./WorkspacePage";

export function ChatPage() {
  const queryClient = useQueryClient();
  const { current, isPending, isError, error } = useCurrentWorkspace();
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const conversations = useQuery({
    queryKey: ["conversations", current?.id, ""],
    queryFn: () => api.listConversations(current!.id),
    enabled: Boolean(current),
  });

  useEffect(() => {
    setSelectedId(null);
  }, [current?.id]);

  useEffect(() => {
    const items = conversations.data ?? [];
    if (items.length === 0) {
      if (selectedId !== null) setSelectedId(null);
      return;
    }
    if (!selectedId || !items.some((item) => item.id === selectedId)) {
      setSelectedId(items[0].id);
    }
  }, [conversations.data, selectedId]);

  if (isPending) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner />
      </div>
    );
  }

  if (isError) {
    return (
      <div className="p-6 text-sm text-red-600 dark:text-red-400">{error.message}</div>
    );
  }

  if (!current) return <CreateWorkspaceCard />;

  const selected = (conversations.data ?? []).find((item) => item.id === selectedId);

  return (
    <div className="flex h-full min-h-0">
      <ConversationList
        workspaceId={current.id}
        selectedId={selectedId}
        onSelect={setSelectedId}
      />
      <div className="min-w-0 flex-1">
        <ChatPanel
          key={selectedId ?? "none"}
          workspaceId={current.id}
          conversationId={selectedId}
          conversationTitle={selected?.title ?? ""}
          onConversationsChanged={() => {
            void queryClient.invalidateQueries({
              queryKey: ["conversations", current.id],
            });
          }}
        />
      </div>
    </div>
  );
}
