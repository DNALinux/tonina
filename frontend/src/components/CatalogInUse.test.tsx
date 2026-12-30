import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import type { Catalog } from "../lib/types";
import { CatalogInUse } from "./CatalogInUse";

const catalog = (key: string, name: string): Catalog => ({
  key,
  name,
  description: "",
  skills: [],
  tools: [],
  builtin: true,
});

function renderWith(everything: boolean, selected: string[]) {
  vi.spyOn(api, "catalogs").mockResolvedValue({
    everything,
    selected,
    allowed_tools: null,
    core: catalog("core", "Core"),
    catalogs: [catalog("a", "Single cell"), catalog("b", "Protein")],
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <CatalogInUse />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("CatalogInUse", () => {
  it.each([
    [true, [], "Catalog: Everything"],
    [false, [], "Catalog: None"],
    [false, ["b"], "Catalog: Protein"],
    [false, ["a", "b"], "Catalogs: Single cell, Protein"],
  ])("names the selection (everything: %s, %j)", async (everything, selected, text) => {
    renderWith(everything, selected);
    const link = await screen.findByRole("link", { name: text });
    expect(link).toHaveAttribute("href", "/settings?tab=catalogs");
  });
});
