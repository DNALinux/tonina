import { describe, expect, it } from "vitest";
import { errorMessage, formatBytes, joinPath } from "./format";

describe("formatBytes", () => {
  it("formats small and large values", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(1024)).toBe("1.00 KB");
    expect(formatBytes(1536)).toBe("1.50 KB");
    expect(formatBytes(1024 * 1024)).toBe("1.00 MB");
  });

  it("handles missing values", () => {
    expect(formatBytes(null)).toBe("—");
    expect(formatBytes(undefined)).toBe("—");
  });
});

describe("joinPath", () => {
  it("normalizes separators and empty parts", () => {
    expect(joinPath("data", "reads.fastq.gz")).toBe("data/reads.fastq.gz");
    expect(joinPath("data/", "/sub/", "file.txt")).toBe("data/sub/file.txt");
    expect(joinPath("", "data")).toBe("data");
  });
});

describe("errorMessage", () => {
  it("extracts an Error message and falls back", () => {
    expect(errorMessage(new Error("boom"))).toBe("boom");
    expect(errorMessage("nope")).toBe("Something went wrong.");
  });
});
