# Project: DNALinux — AI-Powered Bioinformatics Workspace (MVP)

## Revision history

- **rev10** (2026-12-14) — adds catalog entries for all Seurat and SRA Toolkit
  operations, with server-owned adapters and real-image verification.
  1. **Seurat is executable through the catalog.** Six versions on
     `dnalinux/scrnaseq_r_workflow:1.0.0` (`sha256:7789d73c…`): load/QC,
     normalize/HVG, HVG report, RPCA integration, cluster/t-SNE, annotate.
     The reviewed R scripts are vendored under
     `backend/apps/runs/seurat_scripts/`; skills remain guidance and are not
     executed as arbitrary code.
  2. **Workspace mount and output root are adapter-owned.** Seurat scripts use
     `/data` as the root of the workspace's `data/` directory, so
     `CommandSpec.mount_point` + `mount_subdir` let the runtime mount
     `<workspace>/data` at `/data`; `adapters.output_roots()` permits `data/`
     outputs. SRA and Seurat outputs are therefore workspace-visible artifacts
     under `data/`; all existing tools keep `results/`.
  3. **Parameters are passed as container environment variables.** Podman argv
     construction now supports `--env` entries derived only from validated
     catalog parameters. Seurat defaults match the skill contracts.
  4. **Seurat input contracts are explicit.** Load/QC requires a TAB-separated
     `samples.tsv` plus all referenced 10x feature/barcode/matrix inputs; the
     adapter copies the manifest to the script's fixed `data/samples.tsv`.
     Downstream steps require the canonical chained `.rds` paths. Annotation
     copies its marker manifest to `data/markers.tsv`.
  5. **SRA Toolkit is executable.** Prefetch and paired/single fasterq-dump use
     `dnalinux/sra-toolkit:3.2.1-deb` (`sha256:25f636f3…`) with network access.
     Prefetch writes `data/sra/<acc>/<acc>.sra`; fasterq-dump writes uncompressed
     FASTQ under `data/sra/<acc>/fastq/`. `vdb-validate` is the archive check.
  6. **Verification.** The full Seurat chain (load → normalize → HVG report →
     RPCA integration → cluster → annotate) ran on a synthetic two-condition
     10x dataset; prefetch, local fasterq-dump, direct fasterq-dump, and
     `vdb-validate` ran against `SRR15536067`. The six-step chain also completed
     through the real Runtime Service with 32 artifacts. The backend suite (112
     tests) covers outputs, commands, env/mount propagation, manifest safety,
     invalid accessions, vendored-script parity, and fake-Podman runtime
     execution.
  7. **Limits.** GEO download was not yet catalogued in this revision (added in
     rev11), so Seurat inputs had to be uploaded or otherwise acquired. The
     catalog cannot infer an SRA run's library layout; the plan must choose the
     paired or single operation. Heavy Seurat steps request 12 GB (host has
     15 GB), tunable in `tool-catalog/tools.yaml`.
