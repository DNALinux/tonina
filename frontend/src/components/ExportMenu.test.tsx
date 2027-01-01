import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import { ExportMenu } from "./ExportMenu";

function renderMenu(props: Partial<Parameters<typeof ExportMenu>[0]> = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <ExportMenu workspaceId="ws-1" conversationId="conv-1" {...props} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("ExportMenu", () => {
  it("is disabled when no conversation is selected", () => {
    renderMenu({ conversationId: null });
    expect(
      screen.getByRole("button", { name: "Export conversation" }),
    ).toBeDisabled();
  });

  it.each([
    ["PDF (full)", "pdf"],
    ["PDF (short)", "pdf-short"],
    ["Markdown (text only)", "markdown"],
    ["Markdown (text + images)", "markdown-zip"],
  ])("lists %s and downloads the exported file", async (label, format) => {
    const createObjectURL = vi.fn(() => "blob:export");
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      value: createObjectURL,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      configurable: true,
      value: revokeObjectURL,
    });
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    const exportSpy = vi
      .spyOn(api, "exportConversation")
      .mockResolvedValue({
        blob: new Blob(["%PDF-1.4"], { type: "application/pdf" }),
        filename: "notes.pdf",
      });

    const user = userEvent.setup();
    renderMenu();
    await user.click(screen.getByRole("button", { name: "Export conversation" }));
    expect(screen.getAllByRole("menuitem")).toHaveLength(4);
    await user.click(screen.getByText(label));

    await waitFor(() => {
      expect(exportSpy).toHaveBeenCalledWith("ws-1", "conv-1", format);
    });
    await waitFor(() => {
      expect(clickSpy).toHaveBeenCalled();
    });
    expect(createObjectURL).toHaveBeenCalled();
    const anchor = clickSpy.mock.instances[0] as unknown as HTMLAnchorElement;
    expect(anchor.download).toBe("notes.pdf");
  });

  it("shows export errors in the menu", async () => {
    vi.spyOn(api, "exportConversation").mockRejectedValue(
      new Error("Export failed."),
    );
    const user = userEvent.setup();
    renderMenu();
    await user.click(screen.getByRole("button", { name: "Export conversation" }));
    await user.click(screen.getByText("PDF (full)"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Export failed.");
  });
});
