import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ChatMessageBubble } from "./ChatMessageBubble";
import type { ChatMessage } from "../lib/types";

function message(role: ChatMessage["role"], content: string): ChatMessage {
  return {
    id: "m1",
    role,
    content,
    status: "complete",
    model: "hermes-agent",
    created_at: "2026-12-13T20:00:00Z",
  };
}

describe("ChatMessageBubble", () => {
  it("renders assistant Markdown including a highlighted code block", () => {
    const { container } = render(
      <ChatMessageBubble
        message={message("assistant", "Here is code:\n\n```python\nprint('hi')\n```")}
        isLastAssistant
        streaming={false}
        onCopy={vi.fn()}
        onRegenerate={vi.fn()}
      />,
    );
    expect(screen.getByText(/Here is code/)).toBeInTheDocument();
    expect(container.querySelector("pre code")?.textContent).toContain("print('hi')");
    expect(screen.getByRole("button", { name: /Regenerate response/i })).toBeInTheDocument();
  });

  it("renders user text literally", () => {
    render(
      <ChatMessageBubble
        message={message("user", "**not bold**")}
        isLastAssistant={false}
        streaming={false}
        onCopy={vi.fn()}
        onRegenerate={vi.fn()}
      />,
    );
    expect(screen.getByText("**not bold**")).toBeInTheDocument();
  });
});
