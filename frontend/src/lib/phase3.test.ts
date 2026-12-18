import { describe, expect, it } from "vitest";
import {
  canonicalPath,
  formatCommand,
  formatParameters,
  isImageArtifact,
  isRunActive,
  runStatusTone,
  statusLabel,
  validationSummary,
} from "./phase3";
import type { RunStep } from "./types";

function step(validation: RunStep["validation"]): RunStep {
  return {
    id: "s1",
    index: 0,
    step_key: "s1",
    tool_version_id: "t1",
    tool_display: "FastQC 0.12.1",
    status: "completed",
    parameters: {},
    inputs: {},
    input_paths: {},
    outputs: {},
    command: [],
    resources: {},
    network: false,
    image_tag: "0.12.1",
    image_digest: "sha256:x",
    container_name: "",
    exit_code: 0,
    validation,
    error: "",
    failure_stage: "",
    log_tail: "",
    started_at: null,
    completed_at: null,
  };
}

describe("phase 3 helpers", () => {
  it("labels statuses and identifies active runs", () => {
    expect(statusLabel("validating")).toBe("Validating outputs");
    expect(statusLabel("custom")).toBe("custom");
    expect(isRunActive("running")).toBe(true);
    expect(isRunActive("completed")).toBe(false);
  });

  it("maps status tones", () => {
    expect(runStatusTone("failed")).toContain("red");
    expect(runStatusTone("completed")).toContain("emerald");
    expect(runStatusTone("running")).toContain("sky");
  });

  it("formats canonical paths and parameters", () => {
    expect(canonicalPath("results/fastqc/r1_fastqc.html")).toBe(
      "/workspace/results/fastqc/r1_fastqc.html",
    );
    expect(formatParameters({ threads: 2 })).toBe("threads=2");
    expect(formatParameters({})).toBe("defaults");
    expect(
      formatCommand(["via-align", "/workspace/data/a.cif", "-o", "/workspace/out file.tsv"]),
    ).toBe("via-align /workspace/data/a.cif -o '/workspace/out file.tsv'");
    expect(formatCommand([])).toBe("");
  });

  it("detects PNG and JPEG artifacts for image previews", () => {
    expect(isImageArtifact("results/plot.png")).toBe(true);
    expect(isImageArtifact("results/plot.JPG")).toBe(true);
    expect(isImageArtifact("results/plot.jpeg")).toBe(true);
    expect(isImageArtifact("results/report.html")).toBe(false);
    expect(isImageArtifact("results/plot", "png")).toBe(true);
  });

  it("summarizes validation checks", () => {
    expect(validationSummary(step({ checks: [] }))).toBe("No validation record");
    expect(
      validationSummary(
        step({
          checks: [
            { check: "a", ok: true },
            { check: "b", ok: false },
          ],
        }),
      ),
    ).toBe("1 of 2 checks failed");
  });
});
