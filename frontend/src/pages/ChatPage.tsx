import { useQueryClient } from "@tanstack/react-query";
import { useCurrentWorkspace } from "../hooks/useWorkspaces";
import { useCurrentConversation } from "../hooks/useConversation";
import { Spinner } from "../components/ui/Spinner";
import { ChatPanel } from "../components/ChatPanel";
import { CreateWorkspaceCard } from "./WorkspacePage";

export function ChatPage() {
  const queryClient = useQueryClient();
  const { current, isPending, isError, error } = useCurrentWorkspace();
  const {
    current: conversation,
    isPending: conversationsPending,
    isError: conversationsError,
    error: conversationsErrorObject,
  } = useCurrentConversation(current?.id ?? null);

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

  if (conversationsPending) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner />
      </div>
    );
  }

  if (conversationsError) {
    return (
      <div className="p-6 text-sm text-red-600 dark:text-red-400">
        {conversationsErrorObject.message}
      </div>
    );
  }

  return (
    <ChatPanel
      key={conversation?.id ?? "none"}
      workspaceId={current.id}
      conversationId={conversation?.id ?? null}
      conversationTitle={conversation?.title ?? ""}
      onConversationsChanged={() => {
        void queryClient.invalidateQueries({
          queryKey: ["conversations", current.id],
        });
      }}
    />
  );
}
