import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import type { AnalysisPlan, PlanRunSummary, Workspace } from "../lib/types";
import { useChatStore } from "../store/chat";
import { PlansPage } from "./PlansPage";

function renderPlan(run: Partial<PlanRunSummary>, conversationId: string | null = "c2") {
  vi.spyOn(api, "listWorkspaces").mockResolvedValue([
    { id: "w1", name: "Lab", is_default: true, settings: {} } as Workspace,
  ]);
  vi.spyOn(api, "listPlans").mockResolvedValue([
    {
      id: "p1",
      workspace_id: "w1",
      conversation_id: conversationId,
      goal: "Check the reads",
      status: "approved",
      steps: [],
      stripped_fields: [],
      created_at: "2026-12-31T10:00:00Z",
      latest_run: {
        id: "12345678-run",
        status: "running",
        error: "",
        step_count: 1,
        steps_completed: 0,
        current_step: "",
        current_step_status: "",
        reply_status: "pending",
        ...run,
      },
    } as unknown as AnalysisPlan,
  ]);
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MemoryRouter>
        <PlansPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.restoreAllMocks());

describe("PlansPage reply note", () => {
  it("says where the assistant will reply and opens that chat", async () => {
    renderPlan({});
    expect(
      await screen.findByText(/will reply in the chat when this run ends/),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("link", { name: "Open chat" }));
    expect(useChatStore.getState().currentByWorkspace.w1).toBe("c2");
  });

  it.each([
    ["replies are off", { reply_status: "" as const }, "c2"],
    ["the run was cancelled", { status: "cancelled" as const }, "c2"],
    ["the plan did not come from a chat", {}, null],
  ])("shows no note when %s", async (_reason, run, conversationId) => {
    renderPlan(run, conversationId);
    expect(await screen.findByText("Run 12345678")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open chat" })).not.toBeInTheDocument();
  });
});
