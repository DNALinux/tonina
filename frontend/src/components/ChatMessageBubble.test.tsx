import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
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

  it("shows a run report as one line with a link to the run", () => {
    render(
      <MemoryRouter>
        <ChatMessageBubble
          message={{
            ...message("system", "[Automatic report from Tonina]"),
            metadata: {
              kind: "run_report",
              run_id: "run-1",
              goal: "Check the reads",
              status: "failed",
            },
          }}
          isLastAssistant={false}
          streaming={false}
          onCopy={vi.fn()}
          onRegenerate={vi.fn()}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText("Run failed: Check the reads")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View run" })).toHaveAttribute(
      "href",
      "/runs?run=run-1",
    );
    expect(screen.queryByText(/Automatic report/)).not.toBeInTheDocument();
  });
});
