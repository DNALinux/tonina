---
name: biofigure
description: Publication-ready figures for biological and multi-omics data with BioFigure 3.9.4 - figure catalog search, R/ggplot2 and ComplexHeatmap rendering, journal layouts, design and statistical gates, and editable code
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, visualization, figures, publication-figures, ggplot2, complexheatmap, r, matplotlib, multi-omics, journal-layouts, volcano, heatmap, boxplot, phylogeny, synteny]
    category: bioinformatics
    requires_toolsets: [terminal]
---

# BioFigure — Publication-Ready Biological Figures

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), substitute `docker` in place of `podman` — all flags used are identical. The container runs as `root`; under Docker on Linux outputs in the mounted directory are owned by root, so add `--user $(id -u):$(id -g)` if that matters.

Generate publication-grade figures for papers, posters and grants from biological and multi-omics data with **BioFigure 3.9.4**, an agent skill for choosing, drawing, reviewing and revising scientific figures. The image carries the complete upstream skill tree, a 454-record figure reference catalog, 39 figure-type categories, seven self-contained synthetic examples, and the locked R/Python runtime.

Use image `dnalinux/biofigure:3.9.4-src` (multi-arch `linux/amd64` + `linux/arm64`, ~2 GB, runs offline). The container works natively on both architectures; do not force `--platform` unless you need a specific one.

BioFigure is a **skill, not a one-shot plotting CLI**. Rendering runs through mandatory design, evidence and inspection gates (prepare → Design Spec → authorize → render → inspect → checkpoint ledger). `biofigure` exposes the workflow commands; the bundled `SKILL.md`, `references/` and `scripts/` define the gates.

## In Tonina

When these tools are available, do **not** run `podman`, create a plan step, or
execute plotting code. Tonina authored figures render automatically:

1. Use `search_biofigure_catalog`, `list_biofigure_references`,
   `read_biofigure_reference`, and `profile_figure_data` for trusted guidance.
2. `create_figure_workflow`, write `request.yaml`, `design-spec.yaml`, one
   `render.R` or `render.py` entrypoint (plus supporting text) with
   `write_figure_draft_file`, and attach data with `attach_figure_input`.
3. Use the returned input `container_path` (`/ftmp/input/...`) in specs and
   code. Draft files are at `/ftmp/draft/...`; write rendered outputs under
   `/ftmp/results/...`.
4. Run `validate_figure_workflow` and fix failures. Then call
   `submit_figure_workflow`; this seals an immutable revision, queues the
   isolated worker immediately, and publishes the PNG/PDF, source and
   provenance under `results/biofigure/` automatically. There is no user
   code-approval or visual-acceptance step. Report the returned `reply_path`
   and use `get_figure_workflow` to check completion, errors and published
   paths.
5. If the render fails, fix the draft entrypoint/spec and validate and submit
   again; a new revision and render are queued automatically.
6. You are already authorized by the user's figure request to choose the
   BioFigure reference mode, design decisions, and rendering path. Never ask
   the user for authorization, permission, confirmation, or to pick among
   options. Never stop at a gate asking the user to approve marking a
   reference reviewed. Choose the mode supported by evidence you can actually
   access, satisfy its validator rules, and finish the figure.

The worker performs the BioFigure gates itself. It runs trusted preparation and
Design Spec validation, then issues a single-use render authorization at
`/ftmp/authorization.json` bound to the sealed script, helper and inputs.

Generated entrypoint requirements in Tonina:

- The worker invokes the entrypoint with **no CLI arguments** as
  `Rscript /ftmp/draft/render.R` (or the Python interpreter for `render.py`).
  Never design `render.R` around a 6-argument portable runner,
  `render-config.json`, or command-line arguments.
- Read paths from environment variables, with these defaults:
  `BIOFIGURE_DRAFT_DIR=/ftmp/draft`, `BIOFIGURE_INPUT_DIR=/ftmp/input`,
  `BIOFIGURE_OUTPUT_DIR=/ftmp/results` (alias `BIOFIGURE_RESULT_DIR`),
  `BIOFIGURE_SKILL_ROOT=/opt/biofigure`,
  `BIOFIGURE_AUTHORIZATION=/ftmp/authorization.json`. Write PNG/PDF and audit
  outputs under `/ftmp/results/`. List attached inputs from
  `/ftmp/input` (the worker mounts each at `/ftmp/input/<workspace path>`).
- Pass `authorization = "/ftmp/authorization.json"` to `bf_render_png()` (R) or
  `bf_render()` (Python).
- Bind sources in the canonical order the worker authorizes:
  - R: `source_files = c("/ftmp/draft/render.R",
    "/opt/biofigure/scripts/figure_style.R", "/ftmp/draft/design-spec.yaml",
    <attached input container paths sorted by path>)`.
  - Python: pass `design_spec="/ftmp/draft/design-spec.yaml"` separately and
    `source_files = [Path(__file__), Path(bf.__file__), <attached input paths
    sorted by path>]`.
- Do not assume `as.matrix()` preserves row names. For CSV matrices, assign
  explicit row names from the ID column or use integer indices when filtering
  rows; a zero-column PCA matrix produces
  `Error in svd(x, nu = 0, nv = k) : a dimension is zero`.
- `request.yaml` must use BioFigure's exact routing vocabulary:
  `primary_domain` is one of `transcriptomics-metabolomics-multiomics`,
  `single-cell-spatial`, `chromatin-epigenome`, `genome-sequence-variation`,
  `phylogeny-synteny-gene-family`, `imaging-assay`, `machine-learning`,
  `schematic-mechanism`, or `multipanel`; `primary_role` is one of `QC`,
  `discovery`, `comparison`, `structure`, `mechanism`, `validation`,
  `prediction`, or `robustness-model-evaluation` (use uppercase `QC`).
  Never invent values such as `transcriptomics`, `distribution`, or lowercase
  `qc`. When `validate_figure_workflow` fails, read `validation.errors` and
  the `prepare` step's `log_tail` for the exact `prepare_figure.py` message
  and correct that field instead of retrying variants blindly.
- Read `patterns/index.yaml` (or `list_biofigure_references`) and the selected
  pattern card at `patterns/<path>` with `read_biofigure_reference` before
  writing `request.yaml`/`design-spec.yaml`. The pattern card fixes the exact
  `domain` values and `scientific_task`; set both request and spec
  `figure_task` (and `reference_evidence.retrieval_query.task`) to the
  pattern's `scientific_task` value, and `retrieval_query.pattern` to
  `selected_pattern`.
- `reference_mode: original` is the default for new designs. In original mode
  `design-spec.yaml` must NOT contain `reference_evidence.selected_atlas_ids`,
  `primary_source`, `primary_source_lock`, `learned_method_reuse`,
  `supplemental_case_ids`, or any `design_target.reference` /
  `design_target.reference_opened` field — not even `null`, `"none"`, or
  `[NONE]`. Use `reference_evidence.design_precedent` with
  `policy_id: reference-first-v1`, `strategy: pattern-fallback` for an
  original design adaption, reject every discovered candidate with a reason,
  include `fallback_reason`, and write the six concrete `review` fields.
- `reference-guided`/`reviewed-reference` requires a reference you actually
  opened (`inspection.figure_opened: true`) plus code read. If you cannot open
  the reference image through available tools, do not mark it opened and do
  not ask the user to authorize it; use `original` + `pattern-fallback`
  instead (or `packaged-replay` only when its exact sealed recipe applies).
  Never fabricate flags and never ask the user to choose a mode.
- When a figure run fails, call `get_figure_workflow` and read the failed
  run's `runs[].logs` (which contains the worker error and stderr); fix the
  draft and resubmit yourself. Never ask the user to retrieve logs or run a
  standalone script manually. Keep the final reply concise: report the figure
  and its published path, or one actionable error.
- Server/upstream preflight checks are advisory; code-written receipts are
  untrusted diagnostics.

## When to Use

**Appropriate scenarios:**
- Choosing an appropriate chart for a biological question and data shape (differential expression, distributions, composition, single-cell, enrichment, genome, phylogeny, multi-omics, multi-panel)
- Publication-ready figures from CSV/TSV data: boxplots, heatmaps, volcano plots, dot/bubble plots, phylogenies, synteny/genome tracks, and more
- Reproducing or adapting a reference figure or method from the built-in catalog
- Reviewing and revising a figure for journal layout, typography, palette, text placement and statistical annotation
- Delivering editable R (`ggplot2`, `ComplexHeatmap`) or Python (`matplotlib`) code plus PNG/PDF output and an audit trail

**Not suitable for:**
- 3D protein/nucleic-acid structure renders → use the `protein_figure` skill (PyMOL-PUB)
- Interactive dashboards or web visualization
- Simple image format conversion or screenshot capture
- Statistical analysis on its own; BioFigure runs declared comparisons before plotting, but it is not a general analysis suite

## Procedure

All commands mount the current directory at `/ftmp` and use it as the working directory. Inputs and outputs live in the mounted directory. Inside scripts and YAML specs, refer to host files by their `/ftmp/...` paths (for example `/ftmp/data/expression.csv`).

### 1. Inspect the bundled skill and runtime

```bash
podman run --rm dnalinux/biofigure:3.9.4-src biofigure --version
podman run --rm dnalinux/biofigure:3.9.4-src biofigure --help
podman run --rm dnalinux/biofigure:3.9.4-src biofigure find --list-types
```

Read the upstream entry point and the gate references inside the container (they are mostly in Chinese; the CLI and receipts are English):

```bash
podman run --rm dnalinux/biofigure:3.9.4-src cat /opt/biofigure/SKILL.md
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
  sh -c 'cp -r /opt/biofigure/references /opt/biofigure/schemas /ftmp/'
```

Inside the image:

| Path | Contents |
|---|---|
| `/opt/biofigure/SKILL.md` | Upstream agent skill entry (Chinese) |
| `/opt/biofigure/scripts/` | Workflow CLI and helpers (`run_public_example.py`, `prepare_figure.py`, `authorize_render.py`, `validate_design_spec.py`, `validate_checkpoints.py`, `figure_style.R`, `figure_style.py`, ...) |
| `/opt/biofigure/references/` | Gate and chart references (`workflow.md`, `figure-execution-gates.md`, `reference-modes.md`, `selection.md`, `r-rendering.md`, `python-rendering.md`, `enforced-execution.md`, `export.md`, `heatmaps.md`, `palette-system.md`, `layout.md`, `statistics-workflow.md`, ...) |
| `/opt/biofigure/schemas/` | Request, Design Spec, checkpoint ledger, data profile and inspection schemas; `schemas/examples/` has `marker-dotplot.yaml` and `project-style.yaml` |
| `/opt/biofigure/examples/portable/` | Seven synthetic examples (`boxplot`, `heatmap`, `dense-heatmap`, `bubble`, `volcano`, `synteny`, `phylogeny`) with data, metadata, provenance and shared `render.R` |
| `/opt/biofigure/patterns/`, `atlas/` | Pattern definitions and the figure reference/atlas corpus |
| `/opt/biofigure/R-library/` | Locked R package library |
| `/ftmp` | Writable mount and `HOME` |

The installed runtime is pinned: **R 4.6.1** with ggplot2 4.0.3, ragg 1.5.2, systemfonts 1.3.2, jsonlite 2.0.0, yaml 2.3.12, digest 0.6.39, circlize 0.4.18, ape 5.8-1, ggrepel 0.9.8, scales 1.4.0, stringi 1.8.9 and ComplexHeatmap 2.28.0 (Bioconductor 3.23); Python 3.13 venv at `/opt/biofigure-venv` with PyYAML, Pillow and matplotlib; **Arial** fonts; Ghostscript 10 and Poppler.

### 2. Search the figure catalog

```bash
podman run --rm dnalinux/biofigure:3.9.4-src \
  biofigure find --query "volcano plot differential expression"
podman run --rm dnalinux/biofigure:3.9.4-src \
  biofigure find --query "single cell marker dot plot" \
  --type "03_气泡图与DotPlot" --limit 5
podman run --rm dnalinux/biofigure:3.9.4-src \
  biofigure find --case-id SCICASE-045
```

`find` returns compact cards (method ID, title, type tags, score, match reasons, code bindings) from 454 indexed records across 39 categories. Type labels are Chinese (for example `03_气泡图与DotPlot`, `04_火山图`, `08_箱线图`, `26_基因组轨道图`). `--type` takes the full key or label from `--list-types` (for example `03_气泡图与DotPlot` or `气泡图与DotPlot`); the bare number `03` is rejected as ambiguous. `--offline` uses cached previews; `--cards` shows cached local gallery previews and needs a populated local gallery/network, so it may report no matching preview in a fresh offline container.

### 3. Fast path: run a bundled example

The seven portable examples run the complete pipeline end to end: analysis → preparation → CP2 validation → one-time authorization → render → native render receipt. They use synthetic data and are the quickest way to verify the image and see the expected artifacts.

```bash
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
  python3 /opt/biofigure/scripts/run_public_example.py boxplot \
  --output-dir work/boxplot --formats png
```

Other cases: `heatmap`, `dense-heatmap`, `bubble`, `volcano`, `synteny`, `phylogeny` (heatmap exercises ComplexHeatmap).

Outputs in the mounted directory:

- `work/boxplot/boxplot.png` (300 DPI; 1062×885 px for the 90×75 mm boxplot)
- `work/boxplot/boxplot.png.render.json` (native render receipt)
- `work/boxplot/_audit/` — `analysis.json`, `preparation.json`, `figure-request.json`, `design-spec.yaml`, `project-style.yaml`, `authorization-*.json` (single-use), `cp2-validation.json`, `render-config.json`, `statistics.csv`, `run.json`
- With PDF export (the default) also `boxplot.pdf`, `boxplot.pdf.export.json`, `boxplot.pdf.pdf-audit.json`

`--formats` accepts `png` or `pdf png` (the default is `pdf png`; PNG is required for native render evidence). The command prints `"status": "RENDERED_PENDING_VISUAL_REVIEW"` — rendering alone is not visual acceptance.

**Bring your own data (boxplot only).** External input is supported for the boxplot case: a CSV with columns `Sample,Group,Expression`, exactly two groups, at least two confirmed independent samples per group, finite values and no missing expression values. The measurement unit, experimental unit and independence must be declared explicitly:

```bash
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
  python3 /opt/biofigure/scripts/run_public_example.py boxplot \
  --input /ftmp/data/expression.csv \
  --experimental-unit "independent biological replicate" \
  --independence independent --value-unit "TPM" \
  --output-dir work/expression-boxplot --formats pdf png
```

`--independence` accepts only `independent`; paired/repeated designs and technical replicates counted as independent samples are rejected. For other chart types and custom designs, use the full workflow below.

### 4. Full workflow for your own figure

1. **Profile the data.** Check the table shape, columns, missing tokens and declared groups before choosing a mapping:

   ```bash
   podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
     python3 /opt/biofigure/scripts/profile_figure_data.py /ftmp/data/expression.csv \
     --group Group
   ```

   `--group` and `--unit` take **column names** (the unit column holds unit strings), not values. The profile reports facts only — it does not choose a chart, infer statistics or clean data.

2. **Write a figure request YAML.** Required fields: `figure_task`, `data_shape`, `primary_domain`, `primary_role`, `backend`, `deliverable`. Optional but important: `figure_family`, `pattern_id`, `operation`, `reference_mode`, `statistics_required`.

   ```yaml
   figure_task: group-distribution
   figure_family: distribution
   data_shape: "boxplot: 8 independent samples in 2 groups, expression in TPM"
   pattern_id: DIST-BOX-001
   primary_domain: transcriptomics-metabolomics-multiomics
   primary_role: comparison
   backend: R
   deliverable: paper-pdf
   operation: draw
   statistics_required: true
   ```

   `backend`: `R` (default and preferred) or `Python` (fallback only when the user asks, an existing Python workflow must be preserved, or R has no suitable implementation — record the reason). `deliverable`: `quick-png`, `paper-pdf`, `paper-composite`, `editable-vector`, `tiff-submission`. `operation`: `select`, `draw`, `reproduce`, `review`, `revise`. `reference_mode`: `original` (default for new drawings), `reference-guided`, `reproduction`. `figure_family`: `distribution`, `matrix`, `composition`, `network`, `tree`, `genome`, `single-cell`, `enrichment`, `clinical`, `time-series`, `circular`, `map`, `schematic-mechanism`, `multipanel`, `other`.

3. **Prepare and resolve the plan.** Run:

   ```bash
   podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
     python3 /opt/biofigure/scripts/prepare_figure.py request.yaml \
     --output preparation.json
   ```

   A usable receipt returns `"status": "PREFLIGHT_COMPLETE"` with a `method_plan`, `preparation_id` and `design_discovery` candidates. `NEEDS_SPEC` means resolve scientific/data semantics with the user; `INVALID_REQUEST` lists missing or unsupported fields. Do not write plotting code before this passes.

4. **Adapt a reference and write the Figure Design Spec (CP2).** Open the matched reference/pattern and paired code, decide what to keep or reject, and write `design-spec.yaml` (start from `/opt/biofigure/schemas/examples/marker-dotplot.yaml`; the portable audit files show a complete filled example). Lock physical size and font roles in the spec (single-column ≈ 89–90 mm, 1.5-column ≈ 120–136 mm, double-column ≈ 180–183 mm; ordinary text ≥ 6 pt, 5 pt needs an explicit basis). When `prepare_figure.py` returns an original design with no public candidate (for example PCA, UMAP or paired-factor scatter patterns), set `reference_evidence.design_precedent.strategy: pattern-fallback`, list every discovered candidate in `rejected_candidates` with a reason, and write the six `review` fields (`structure`, `code`, `data_mapping`, `typography`, `legend_and_layout`, `adaptation`). Two fields are cross-checked strictly: `text_contract.allowed_text` must contain every rendered string exactly (axis titles, tick labels, legend title and keys, in-panel annotations), and `output_size.size_rationale.longest_label_chars` must equal the longest string in that list. Declare `mark_style_contract` with one entry for every point/line/fill layer (for example `replicate-point`, `dense-point`, `continuous-bubble`, `summary-line`, `uncertainty-band`). Then validate:

   ```bash
   podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
     python3 /opt/biofigure/scripts/validate_design_spec.py design-spec.yaml \
     --preparation-receipt preparation.json
   ```

   CP2 must PASS before any plotting code is written.

5. **Write the plotting script and authorize the render.** R is the primary route: use ggplot2 for standard charts and ComplexHeatmap for matrices, source `figure_style.R`, and render through `bf_render_png()` with measured boxes and allowed text. For `paper-pdf`, after `bf_render_png()` also draw the prepared grob to a PDF device with `bf_pdf_open()` and finalize it with `bf_pdf_finalize()` (the tail of `/opt/biofigure/examples/portable/render.R` shows the exact sequence; it verifies embedded Arial). Python fallback must render a Matplotlib `Figure` through `figure_style.py::bf_render()`; plain `savefig` does not obtain an official receipt. After the script and all inputs exist, issue one single-use authorization binding the receipt, spec, script, helper and every input:

   ```bash
   podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
     python3 /opt/biofigure/scripts/authorize_render.py \
     --receipt preparation.json --design-spec design-spec.yaml \
     --source plot.R --source /opt/biofigure/scripts/figure_style.R \
     --source data.csv --output authorization.json
   ```

   Any change to the script, inputs, spec or helper requires a new authorization. A consumed authorization cannot be reused. The `--source` list given to `authorize_render.py` must match the `source_files` passed to `bf_render_png()` exactly (same paths, same order): script, `figure_style.R`, input data — and inside `source_files` include `design-spec.yaml` as the only `.yaml` file (`bf_render_png()` treats it as the Design Spec).

6. **Inspect the current output (CP3/CP4) and close the ledger.** Open the final PNG (and PDF/SVG when requested) at final physical size and check fonts (Arial embedded in PDF), clipping, overlaps, alignment, semantic colors, white `#FFFFFF` background, and the absence of canvas captions/footers. Re-rendering invalidates prior visual checks. Record the checkpoint ledger and validate it:

   ```bash
   podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
     python3 /opt/biofigure/scripts/validate_checkpoints.py ledger.yaml --json
   ```

   All gates must PASS (exit 0) before delivery. Automated checks and receipts do not replace actually opening the current figure. The gate contract is documented in `/opt/biofigure/references/figure-execution-gates.md` and `/opt/biofigure/references/workflow.md`.

### 5. Optional: install the `all-public` dependency profile

The preinstalled `portable` profile covers the seven public examples and OncoPrint. `all-public` adds specialist Bioconductor packages and pinned HiCExperiment/HiContacts sources for retained public cases; it is not preinstalled and installation needs network access. Install into a mounted library and point R at both libraries:

```bash
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
  Rscript /opt/biofigure/scripts/install_public_dependencies.R \
  --install --library /ftmp/R-library --profile all-public
podman run --rm -v "$(pwd)":/ftmp -w /ftmp \
  -e R_LIBS_USER=/ftmp/R-library:/opt/biofigure/R-library \
  dnalinux/biofigure:3.9.4-src \
  python3 /opt/biofigure/scripts/run_public_example.py boxplot --output-dir work/boxplot
```

## Pitfalls

**BioFigure is a gated agent skill, not a plotting command.** The workflow enforces reference search, preparation, a validated Design Spec, a single-use render authorization bound to actual source files, native render receipts and a checkpoint ledger. Do not bypass gates, hand-edit receipts, or treat `RENDERED_PENDING_VISUAL_REVIEW` / a technical `PASS` receipt as visual acceptance — a human or model must inspect the current image.

**The bundled `SKILL.md` and most `references/*.md` are in Chinese.** CLI help, receipts and JSON/YAML fields are English. Read the bundled files rather than guessing gate fields or thresholds; translate mentally as needed. `LANG=C.UTF-8` is already set in the container.

**Do not change the pinned runtime.** The dependency gate requires R exactly 4.6.1, the locked package versions (ggplot2 4.0.3, ComplexHeatmap 2.28.0, IRanges 2.46.0, ...), Arial and Ghostscript. Do not install a different R, replace PyPI `ggplot2`, or point `R_LIBS_USER` elsewhere unless you are deliberately adding the mounted `all-public` library after the preinstalled one. Silent font fallback is a failure.

**Arial is required by the font gate.** Arial is installed and `fc-cache`-refreshed; verify with `systemfonts` or the dependency check rather than assuming another font is acceptable. Canvas, panel and export backgrounds must be `#FFFFFF`.

**Python is a fallback, not an equal default.** Use Python only when the user requests it, an existing Python-native workflow must be preserved, or R has no suitable implementation — record the reason before the spec. Python renders must go through `figure_style.py::bf_render()` with a Matplotlib Figure; the path deliberately rejects rectangular heatmaps requiring dedicated cell-geometry adapters and MathText/TeX or path-effect text. Switch to R with a new spec if needed, never silently.

**No captions, footers, footnotes, methods prose or AI notes inside the canvas.** Sample design, processing dates, filtering criteria, provenance disclaimers and full legends belong outside the figure (caption/metadata). Only data-bound axis/units/ticks, legends, IDs, panel labels, effect/P/q and compact in-panel `n = 8` are allowed. `allowed_text` and heading authorization do not exempt footer text; CP4 must record an actual `footer_absent` observation on the current image.

**External `--input` is boxplot-only and strict.** The CSV must have `Sample,Group,Expression` with unique samples, exactly two groups, at least two independent samples per group and finite, non-missing expression. Declare `--experimental-unit`, `--independence independent` and `--value-unit`; technical repeats cannot stand in for independent samples, and paired/repeated designs are rejected. Other examples always use their synthetic fixtures.

**`--formats pdf` alone is rejected.** Provide `--formats png` or `--formats pdf png` (default). PNG is required for native render evidence; `paper-pdf` deliverables carry both PDF and PNG preview. PDF export uses Ghostscript and Poppler, and `pdffonts` should show embedded Arial.

**Mount `/ftmp` and work there.** Without `-v "$(pwd)":/ftmp -w /ftmp`, outputs written by the container are lost with `--rm` or hidden inside the container. Inside the container, pass `/ftmp/...` paths in requests, specs and audit-bound source lists. The container runs as `root`; on Linux Docker add `--user $(id -u):$(id -g)` if files come out root-owned.

**On macOS with Podman, `/tmp` is not shared with the Podman machine.** Binding `-v /tmp/plots:/ftmp` can fail with `statfs /tmp/plots: no such file or directory`. Run the container from a work directory under your home directory (for example `~/biofigure-work`), then copy the finished outputs to `/tmp/plots` or another host-only destination.

**`find --limit` is bounded to 1–5.** Larger values fail with `limit must be between 1 and 5`; filter with `--type` or narrow the query instead.

**`HOME` is `/ftmp`, and update checks are off.** `BIOFIGURE_UPDATE_CHECK=off` is set; `biofigure update --notice` produces no release notice offline, so do not wait on it. Caches and user config land in the mounted directory. The image is ~2 GB — after the pull, rendering runs offline; only `all-public` installation or gallery/network features need connectivity.

**`profile_figure_data.py --group/--unit` take column names.** Passing `--unit "a.u."` fails with `unknown column`; pass the name of a column that contains units, or omit `--unit`. The profile reports facts only and never selects a chart or runs statistics.

**`find --cards` depends on the local gallery.** A fresh offline container may report “no matching preview” for `--cards`; `find --query` and `--list-types` work offline over the indexed catalog. Do not claim to have viewed a preview unless you actually opened the image.

**Do not reuse old gates after a change.** Any re-render needs fresh authorization and fresh inspection; changing only color still requires updating palette/spec/authorization and re-checking the current PNG/PDF. Reuse only when inputs, bindings and rendered source are unchanged.

## Verification

Check the CLI and runtime dependency gate:

```bash
podman run --rm dnalinux/biofigure:3.9.4-src biofigure --version
# BioFigure 3.9.4
podman run --rm dnalinux/biofigure:3.9.4-src \
  Rscript /opt/biofigure/scripts/install_public_dependencies.R \
  --check --profile portable
```

The check prints JSON with `"status": "READY"`, `"R_version": "4.6.1"`, `"expected_Bioconductor": "3.23"`, `"target_font_present": true`, `"ghostscript": {"available": true, ...}` and all locked packages present.

List the figure catalog types and search:

```bash
podman run --rm dnalinux/biofigure:3.9.4-src biofigure find --list-types
podman run --rm dnalinux/biofigure:3.9.4-src \
  biofigure find --query "volcano plot differential expression" --limit 3
```

`--list-types` returns 39 categories; the volcano query returns cards with `method_id`, `title`, `type_tags` and `match_reasons`.

Run the boxplot example and inspect its output:

```bash
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
  python3 /opt/biofigure/scripts/run_public_example.py boxplot \
  --output-dir work/boxplot --formats pdf png
ls -l work/boxplot/boxplot.png work/boxplot/boxplot.pdf work/boxplot/boxplot.png.render.json
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
  python3 -c "from PIL import Image; im=Image.open('/ftmp/work/boxplot/boxplot.png'); print(im.size, im.info.get('dpi'))"
```

Expected: JSON status `RENDERED_PENDING_VISUAL_REVIEW`; `boxplot.png` at 1062×885 px with 300 DPI, plus `boxplot.pdf` and `_audit/run.json`. To check the embedded font, run Poppler inside the image (it includes `pdffonts`; the host may not):

```bash
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/biofigure:3.9.4-src \
  pdffonts /ftmp/work/boxplot/boxplot.pdf
```

It lists an embedded `ArialMT` TrueType font (`emb yes`). The ComplexHeatmap example (`run_public_example.py heatmap --output-dir work/heatmap --formats png`) renders `heatmap.png` at 1062×885 px, 300 DPI.

## Key Options

| Command / option | Description |
|---|---|
| `biofigure find --query Q [--type TYPE_KEY_OR_LABEL] [--limit N] [--case-id ID] [--offline]` | Search the 454-record figure reference catalog; `--type` takes an exact key/label from `--list-types`; `--cards` requests local gallery previews |
| `biofigure find --list-types` | List the 39 figure-type categories with counts |
| `biofigure profile INPUT [--group COL] [--unit COL] [--missing-token T] [--join-to FILE --join-key A B]` | Profile CSV/TSV facts and explicit key/missing checks |
| `biofigure prepare REQUEST.yaml --output RECEIPT.json` | Validate request, route pattern/reference, emit preparation receipt |
| `biofigure check LEDGER --json` | Validate a checkpoint ledger through the gates |
| `biofigure gallery ...` / `biofigure feedback ...` | Manage local personal references/taste and the feedback-learning queue |
| `biofigure preview-time OUTPUT_DIR [--input DIR] [--save]` | Checked descriptive preview for two-condition time-response data |
| `python3 /opt/biofigure/scripts/run_public_example.py CASE --output-dir DIR [--input CSV --experimental-unit U --independence independent --value-unit V] [--formats png\|pdf png]` | Run a complete portable example end to end; `CASE` is `boxplot`, `heatmap`, `dense-heatmap`, `bubble`, `volcano`, `synteny` or `phylogeny` |
| `validate_design_spec.py SPEC [--preparation-receipt FILE]` | Validate the Figure Design Spec (CP2) |
| `authorize_render.py --receipt R --design-spec S --source F... --output AUTH [--consume]` | Issue one-time render authorization bound to actual source files |
| `validate_checkpoints.py LEDGER [--json]` | Validate checkpoint ledger and run required critics |
| `install_public_dependencies.R --check --profile portable` | Verify runtime/font/package gate |
| `install_public_dependencies.R --install --library DIR --profile all-public` | Install optional specialist profile into a mounted R library |

Container paths: skill root `/opt/biofigure/`, scripts `/opt/biofigure/scripts/`, references `/opt/biofigure/references/`, schemas `/opt/biofigure/schemas/`, examples `/opt/biofigure/examples/portable/`, R library `/opt/biofigure/R-library/`, Python venv `/opt/biofigure-venv/`, work mount `/ftmp`.

## Citation

BioFigure 3.9.4 — scientific figure design skill for coding assistants with editable R/Python code for biological and multi-omics data. Upstream repository: https://github.com/Woyekun-cell/BioFigure (tag `v3.9.4`, MIT license). Container source and build details: https://github.com/DNALinux/OmicsContainers/tree/main/containers/biofigure

If you use specific components, cite them as appropriate: ggplot2 (Wickham et al.), ComplexHeatmap (Gu, Eils & Schlesner, *Bioinformatics* 2016), and the original figure/method sources recorded in the BioFigure catalog cards and reference files. Arial fonts are redistributed under the Microsoft core fonts EULA; R/Bioconductor and Python packages retain their own licenses (see `/opt/biofigure/NOTICE.md` and `/opt/biofigure/licenses/`).
