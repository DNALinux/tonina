import type { ChatMessage } from "./types";

export function upsertMessage(
  messages: ChatMessage[],
  next: ChatMessage,
): ChatMessage[] {
  const index = messages.findIndex((message) => message.id === next.id);
  if (index === -1) return [...messages, next];
  const copy = messages.slice();
  copy[index] = { ...messages[index], ...next };
  return copy;
}

export function applyDelta(
  messages: ChatMessage[],
  messageId: string,
  delta: string,
): ChatMessage[] {
  return messages.map((message) =>
    message.id === messageId
      ? { ...message, content: message.content + delta }
      : message,
  );
}

export function removeTemporary(messages: ChatMessage[]): ChatMessage[] {
  return messages.filter((message) => !message.id.startsWith("temp-"));
}

/** Keep everything up to and including the last user message or run report. */
export function dropTrailingAssistant(messages: ChatMessage[]): ChatMessage[] {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    if (messages[index].role !== "assistant") {
      return messages.slice(0, index + 1);
    }
  }
  return [];
}

export function lastAssistantId(messages: ChatMessage[]): string | null {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    if (messages[index].role === "assistant") return messages[index].id;
  }
  return null;
}
