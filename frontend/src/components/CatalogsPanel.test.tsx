import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import type { CatalogOverview, ToolImages } from "../lib/types";
import { CatalogsPanel } from "./CatalogsPanel";

const catalog = (key: string, name: string, builtin = true) => ({
  key,
  name,
  description: `${name} things`,
  skills: ["fastqc"],
  tools: ["fastqc"],
  builtin,
});

const overview: CatalogOverview = {
  everything: true,
  selected: [],
  allowed_tools: null,
  core: { ...catalog("core", "Core"), description: "Figures. Always on." },
  catalogs: [catalog("protein", "Protein"), catalog("id-1", "Mine", false)],
};

const images: ToolImages = {
  can_remove: true,
  images: [
    {
      ref: "docker.io/dnalinux/bwa@sha256:abcdef123456",
      label: "docker.io/dnalinux/bwa:1",
      tools: ["bwa"],
      downloaded: true,
      size_bytes: 1024,
      removable: true,
      download_status: null,
      download_error: "",
    },
    {
      ref: "docker.io/dnalinux/pydock@sha256:bb",
      label: "docker.io/dnalinux/pydock:1",
      tools: ["pydock"],
      downloaded: false,
      size_bytes: null,
      removable: false,
      download_status: null,
      download_error: "",
    },
  ],
};

function renderPanel(data: CatalogOverview = overview) {
  vi.spyOn(api, "catalogs").mockResolvedValue(data);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <CatalogsPanel />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.spyOn(api, "toolImages").mockResolvedValue(images);
  vi.spyOn(api, "catalogItems").mockResolvedValue({
    skills: [
      { name: "bwa-mem", description: "Map reads", tools: ["bwa"] },
      { name: "gatk", description: "Call variants", tools: [] },
    ],
    tools: [{ slug: "bwa", name: "BWA", description: "Aligner" }],
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("CatalogsPanel", () => {
  it("turns a catalog on, and can turn the last one off", async () => {
    const select = vi.spyOn(api, "selectCatalogs").mockResolvedValue(overview);
    const { unmount } = renderPanel();
    await userEvent.click(await screen.findByRole("checkbox", { name: "Protein" }));
    expect(select).toHaveBeenCalledWith(false, ["protein"]);
    unmount();

    renderPanel({ ...overview, everything: false, selected: ["protein"] });
    await userEvent.click(await screen.findByRole("checkbox", { name: "Protein" }));
    expect(select).toHaveBeenLastCalledWith(false, []);
  });

  it("says that no tools are left only when no catalog is on", async () => {
    const { unmount } = renderPanel({ ...overview, everything: false });
    expect(await screen.findByText(/No catalog is on/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Everything" })).not.toBeChecked();
    unmount();

    renderPanel();
    await screen.findByRole("checkbox", { name: "Everything" });
    expect(screen.queryByText(/No catalog is on/)).toBeNull();
  });

  it("creates a catalog and picks a skill's tool with it", async () => {
    const save = vi.spyOn(api, "saveCatalog").mockResolvedValue({ key: "new" });
    renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: "New catalog" }));
    const dialog = screen.getByRole("dialog", { name: "New catalog" });
    await userEvent.type(within(dialog).getByLabelText("Name"), "Mapping");
    await userEvent.click(
      await within(dialog).findByRole("checkbox", { name: "Skill bwa-mem" }),
    );
    expect(within(dialog).getByRole("checkbox", { name: "Tool BWA" })).toBeChecked();
    await userEvent.click(within(dialog).getByRole("button", { name: "Create catalog" }));
    expect(save).toHaveBeenCalledWith(
      { name: "Mapping", description: "", skills: ["bwa-mem"], tools: ["bwa"] },
      undefined,
    );
  });

  it("explains skills and tools when the question mark is clicked", async () => {
    renderPanel();
    const help = await screen.findByRole("button", { name: "What are skills and tools?" });
    expect(screen.getByText(/A skill is knowledge/)).not.toBeVisible();
    await userEvent.click(help);
    expect(screen.getByText(/A skill is knowledge/)).toBeVisible();
    await userEvent.click(help);
    expect(screen.getByText(/A skill is knowledge/)).not.toBeVisible();
  });

  it("only lets users edit and delete their own catalogs", async () => {
    renderPanel();
    expect(await screen.findByRole("button", { name: "Edit Mine" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit Protein" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete Protein" })).toBeNull();
    expect(screen.getByRole("link", { name: "Export Protein to a file" })).toHaveAttribute(
      "href",
      "/api/v1/catalogs/protein/export/",
    );
  });

  it("explains that customizing a copy leaves the original alone", async () => {
    renderPanel();
    await userEvent.click(
      await screen.findByRole("button", { name: "Customize a copy of Protein" }),
    );
    const dialog = screen.getByRole("dialog", { name: "New catalog from “Protein”" });
    expect(dialog).toHaveTextContent("“Protein” stays as it is");
    expect(within(dialog).getByLabelText("Name")).toHaveValue("Protein copy");
  });

  it("imports a file and says what this server lacks", async () => {
    const importCatalog = vi.spyOn(api, "importCatalog").mockResolvedValue({
      key: "x",
      name: "Shared",
      missing: { skills: ["other"], tools: [] },
    });
    renderPanel();
    const input = await screen.findByLabelText("Import catalog file");
    await userEvent.upload(
      input,
      new File(['{"name":"Shared"}'], "a.json", { type: "application/json" }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Skipped, not on this server: other.",
    );
    expect(importCatalog).toHaveBeenCalledWith({ name: "Shared" });

    await userEvent.upload(
      input,
      new File(["not json"], "b.json", { type: "application/json" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "not a Tonina catalog file",
    );
  });

  it("removes only unused images, after confirmation", async () => {
    const remove = vi
      .spyOn(api, "removeImages")
      .mockResolvedValue({ removed: [], failed: [] });
    renderPanel();
    const name = await screen.findByText("dnalinux/bwa:1");
    expect(name).toHaveTextContent("dnalinux/bwa:1 abcdef");
    await userEvent.click(
      await screen.findByRole("button", { name: "Remove unused Docker images (1)" }),
    );
    expect(remove).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Remove Docker images" }));
    await waitFor(() =>
      expect(remove).toHaveBeenCalledWith(["docker.io/dnalinux/bwa@sha256:abcdef123456"]),
    );
  });
});
