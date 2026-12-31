import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import type { InferenceModelSettings, Workspace, WorkspaceSettings } from "../lib/types";
import { SettingsPage } from "./SettingsPage";

afterEach(() => vi.restoreAllMocks());

function renderSettings(settings: Partial<WorkspaceSettings> = {}) {
  let saved = {
    memory_gb: 4,
    cpu: 2,
    wall_time_seconds: 3600,
    agent_instructions: "",
    ...settings,
  } as WorkspaceSettings;
  const workspace = () =>
    ({ id: "w1", name: "Lab", is_default: true, settings: saved }) as Workspace;
  vi.spyOn(api, "listWorkspaces").mockImplementation(async () => [workspace()]);
  vi.spyOn(api, "inferenceModel").mockResolvedValue({
    provider: "ollama-launch",
    current: "m",
    models: ["m"],
    providers: {},
    can_change: false,
  } as unknown as InferenceModelSettings);
  vi.spyOn(api, "updateWorkspace").mockImplementation(async () => workspace());
  const update = vi.spyOn(api, "updateSettings").mockImplementation(async (_id, data) => {
    saved = { ...saved, ...data };
    return saved;
  });
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MemoryRouter>
        <SettingsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return update;
}

const replies = () =>
  screen.findByRole("checkbox", { name: /The assistant replies in the chat/ });

describe("SettingsPage replies after runs", () => {
  it("is on for a workspace without the setting, and saves when turned off", async () => {
    const update = renderSettings();
    const option = await replies();
    expect(option).toBeChecked();
    await userEvent.click(option);
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect(update.mock.calls[0][1]).toMatchObject({ reply_after_runs: false });
    expect(await replies()).not.toBeChecked();
  });

  it("shows the saved choice", async () => {
    renderSettings({ reply_after_runs: false });
    expect(await replies()).not.toBeChecked();
  });
});
