import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChatSocketEvent } from "../hooks/useChatSocket";
import { api } from "../lib/api";
import type { InferenceStatus } from "../lib/types";
import { ChatPanel } from "./ChatPanel";

const socket = vi.hoisted(() => ({
  emit: (() => undefined) as (event: ChatSocketEvent) => void,
  send: vi.fn(() => true),
}));

vi.mock("../hooks/useChatSocket", () => ({
  useChatSocket: (_id: string | null, onEvent: (event: ChatSocketEvent) => void) => {
    socket.emit = onEvent;
    return { connected: true, reconnecting: false, send: socket.send };
  },
}));
vi.mock("./CatalogInUse", () => ({ CatalogInUse: () => null }));
vi.mock("./ExportMenu", () => ({ ExportMenu: () => null }));

const report = {
  id: "r1",
  role: "system",
  content: "[Automatic report from Tonina]",
  status: "complete",
  metadata: {
    kind: "run_report",
    run_id: "run-1",
    goal: "Check the reads",
    status: "completed",
  },
  created_at: "2026-12-31T10:00:00Z",
};

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  vi.spyOn(api, "listMessages").mockResolvedValue([]);
  vi.spyOn(api, "listPlans").mockResolvedValue([]);
  vi.spyOn(api, "inferenceStatus").mockResolvedValue({
    hermes: {},
    chat: { ready: true },
  } as unknown as InferenceStatus);
});
afterEach(() => vi.restoreAllMocks());

async function renderPanel() {
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MemoryRouter>
        <ChatPanel
          workspaceId="w1"
          conversationId="c1"
          conversationTitle="Reads"
          onConversationsChanged={vi.fn()}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const input = await screen.findByPlaceholderText("Message the assistant…");
  await vi.waitFor(() => expect(input).toBeEnabled());
  return input;
}

describe("ChatPanel and automatic replies", () => {
  it("shows a reply that starts without a message from the user", async () => {
    await renderPanel();
    act(() =>
      socket.emit({
        type: "message.started",
        user_message: report,
        assistant_message_id: "a1",
        regenerate: false,
      } as ChatSocketEvent),
    );
    act(() =>
      socket.emit({
        type: "message.delta",
        message_id: "a1",
        delta: "The run worked.",
      } as ChatSocketEvent),
    );
    expect(screen.getByText("Run completed: Check the reads")).toBeInTheDocument();
    expect(screen.getByText("The run worked.")).toBeInTheDocument();
  });

  it("gives the text back when a reply started at the same moment", async () => {
    const input = await renderPanel();
    await userEvent.type(input, "My question{Enter}");
    expect(socket.send).toHaveBeenCalledWith({
      type: "message.send",
      content: "My question",
    });
    expect(input).toHaveValue("");
    act(() =>
      socket.emit({
        type: "error",
        code: "chat_busy",
        message: "A response is already being generated.",
      } as ChatSocketEvent),
    );
    expect(input).toHaveValue("My question");
  });
});
