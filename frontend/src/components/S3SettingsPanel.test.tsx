import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import type { S3Settings, S3Status } from "../lib/types";
import { S3SettingsPanel } from "./S3SettingsPanel";

const settings: S3Settings = {
  enabled: true,
  bucket: "env-bucket",
  prefix: "team",
  region: "us-east-1",
  endpoint_url: "",
  access_key_id: "",
  secret_configured: false,
  credential_mode: "iam_role",
  force_path_style: false,
  source: "env",
  override_fields: [],
  ready: true,
  errors: [],
  vfs_cache_mode: "writes",
  vfs_cache_max_size: "10G",
};

const status: S3Status = {
  updated_at: "2026-12-23T20:00:00+00:00",
  manager_running: true,
  manager_pid: 123,
  config: settings,
  mounts: [
    {
      workspace_id: "ws-1",
      workspace_name: "Test Workspace",
      directory_name: "abc",
      state: "mounted",
      bucket: "env-bucket",
      prefix: "team",
      remote: "env-bucket/team/abc",
      pid: 456,
      error: "",
      started_at: null,
      updated_at: null,
      mounted: true,
    },
  ],
};

function renderPanel() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <S3SettingsPanel />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("S3SettingsPanel", () => {
  it("shows effective settings and mount status", async () => {
    vi.spyOn(api, "s3Settings").mockResolvedValue(settings);
    vi.spyOn(api, "s3Status").mockResolvedValue(status);
    renderPanel();
    expect(await screen.findByDisplayValue("env-bucket")).toBeInTheDocument();
    expect(screen.getByText(/EC2 instance role \(no keys\)/)).toBeInTheDocument();
    expect(await screen.findByText("Test Workspace")).toBeInTheDocument();
    expect(screen.getByText(/S3 path: env-bucket\/team\/abc/)).toBeInTheDocument();
    expect(screen.getByText("running")).toBeInTheDocument();
  });

  it("saves edited settings and sends a new secret only when entered", async () => {
    vi.spyOn(api, "s3Settings").mockResolvedValue(settings);
    vi.spyOn(api, "s3Status").mockResolvedValue(status);
    const updateSpy = vi.spyOn(api, "updateS3Settings").mockResolvedValue({
      ...settings,
      bucket: "new-bucket",
      override_fields: ["bucket"],
      source: "ui",
    });
    const user = userEvent.setup();
    renderPanel();
    const bucket = await screen.findByDisplayValue("env-bucket");
    await user.clear(bucket);
    await user.type(bucket, "new-bucket");
    await user.click(screen.getByRole("button", { name: /Save S3 settings/ }));
    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith(
        expect.objectContaining({ bucket: "new-bucket", enabled: true }),
      );
    });
    const arg = updateSpy.mock.calls[0][0];
    expect(arg.secret_access_key).toBeUndefined();
  });

  it("tests the connection with the current form values", async () => {
    vi.spyOn(api, "s3Settings").mockResolvedValue(settings);
    vi.spyOn(api, "s3Status").mockResolvedValue(status);
    const testSpy = vi
      .spyOn(api, "testS3")
      .mockResolvedValue({ ok: true, message: "Bucket is reachable." });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByDisplayValue("env-bucket");
    await user.click(screen.getByRole("button", { name: /Test connection/ }));
    await waitFor(() => {
      expect(testSpy).toHaveBeenCalledWith(
        expect.objectContaining({ bucket: "env-bucket", region: "us-east-1" }),
      );
    });
    expect(await screen.findByText("Bucket is reachable.")).toBeInTheDocument();
  });
});
