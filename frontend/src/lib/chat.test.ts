import { describe, expect, it } from "vitest";
import {
  applyDelta,
  dropTrailingAssistant,
  lastAssistantId,
  removeTemporary,
  upsertMessage,
} from "./chat";
import type { ChatMessage } from "./types";

function message(
  id: string,
  role: ChatMessage["role"],
  content = "",
  status: ChatMessage["status"] = "complete",
): ChatMessage {
  return {
    id,
    role,
    content,
    status,
    created_at: "2026-12-13T20:00:00Z",
  };
}

describe("chat message helpers", () => {
  it("upserts and merges messages", () => {
    const original = [message("a", "user", "hi")];
    const added = upsertMessage(original, message("b", "assistant", "hello"));
    expect(added).toHaveLength(2);
    const merged = upsertMessage(added, message("b", "assistant", "hello world"));
    expect(merged).toHaveLength(2);
    expect(merged[1].content).toBe("hello world");
  });

  it("applies a delta only to the target message", () => {
    const messages = [
      message("a", "user", "hi"),
      message("b", "assistant", "", "streaming"),
    ];
    const next = applyDelta(messages, "b", "Hel");
    expect(next[0].content).toBe("hi");
    expect(next[1].content).toBe("Hel");
    expect(applyDelta(next, "b", "lo")[1].content).toBe("Hello");
  });

  it("removes optimistic temporary messages", () => {
    const messages = [
      message("temp-1", "user", "hi"),
      message("a", "assistant", "hello"),
    ];
    expect(removeTemporary(messages).map((item) => item.id)).toEqual(["a"]);
  });

  it("keeps history through the last user message on regenerate", () => {
    const messages = [
      message("u1", "user", "first"),
      message("a1", "assistant", "old answer"),
      message("u2", "user", "second"),
      message("a2", "assistant", "old second answer"),
    ];
    expect(dropTrailingAssistant(messages).map((item) => item.id)).toEqual([
      "u1",
      "a1",
      "u2",
    ]);
  });

  it("keeps the run report when its reply is regenerated", () => {
    const messages = [
      message("u1", "user", "check my reads"),
      message("a1", "assistant", "here is a plan"),
      message("r1", "system", "report"),
      message("a2", "assistant", "old reply to the run"),
    ];
    expect(dropTrailingAssistant(messages).map((item) => item.id)).toEqual([
      "u1",
      "a1",
      "r1",
    ]);
  });

  it("finds the last assistant message", () => {
    const messages = [
      message("a1", "assistant"),
      message("u1", "user"),
      message("a2", "assistant"),
      message("u2", "user"),
    ];
    expect(lastAssistantId(messages)).toBe("a2");
    expect(lastAssistantId([message("u", "user")])).toBeNull();
  });
});
