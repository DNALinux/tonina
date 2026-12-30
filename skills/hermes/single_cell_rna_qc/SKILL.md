---
name: single-cell-rna-qc
description: Quality control of one scRNA-seq sample with scanpy - data-driven (MAD) outlier filtering, mitochondrial cutoff, before/after plots, and filtered .h5ad output; accepts .h5ad, 10x .h5, or 10x features/barcodes/matrix files
version: 1.0.0
platforms: [linux]
metadata:
  hermes:
    tags: [bioinformatics, scrna-seq, single-cell, qc, scanpy, anndata, h5ad, 10x, podman]
    category: bioinformatics
    requires_toolsets: [terminal]
---

## In Tonina

Tonina chat exposes the workspace through DNALinux MCP tools, not a host
terminal. Do not ask the user to run the shell commands below or provide host
paths. Find the input with `list_files`, confirm the thresholds (step 2), then use
`propose_analysis` with the `single-cell-rna-qc` tool:

- version `1.0.1-h5`: one `.h5ad` or 10x `.h5` file in the `counts` slot.
- version `1.0.1-10x-mtx`: the `features`, `barcodes` and `matrix` files of one
  sample, such as those from the GEO sample download.

Propose one step per sample. Results go to `results/single_cell_rna_qc/<sample>/`.

# Single-Cell RNA-seq QC (scanpy)

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Computes QC metrics (counts, detected genes, mitochondrial, ribosomal and hemoglobin content), removes outlier cells, removes rarely detected genes, and draws the distributions before and after. Cell limits come from each dataset's own median and median absolute deviation (MAD), following the scverse best practices.

Companion code: `scripts/run_qc.py` (shipped with this skill). It calls the QC pipeline packaged in the image, and also reads 10x matrix files and refuses raw matrices.

## When to Use

- First QC of a count matrix, one sample at a time
- The downstream analysis is in Python (scanpy, scVI, CellTypist), which reads `.h5ad`
- Cutoffs should adapt to the dataset instead of being fixed in advance

**Not suitable for:**
- The Seurat workflow → use `seurat-load-qc`, which applies fixed cutoffs and writes the `.rds` files that the other `seurat-*` skills need
- Raw FASTQ files → quantify first (for example Cell Ranger)
- Raw 10x matrices (`raw_feature_bc_matrix`) → use the filtered matrix
- Normalized or log-transformed data → QC needs raw counts
- Doublet detection or ambient RNA correction → not included

## Procedure

### 1. Identify the input

| Input | Options |
|-------|---------|
| AnnData `.h5ad`, raw counts in `X` | `--input` |
| 10x `filtered_feature_bc_matrix.h5` | `--input` |
| 10x features/barcodes/matrix files, any names, plain or `.gz` | `--features`, `--barcodes`, `--matrix` |

Run samples separately. Merged samples share one median, which can make a good sample look like an outlier.

### 2. Confirm the thresholds with the user (required gate)

Show this table and ask whether to keep the defaults. **Do not run until the user has answered.**

| Option | Default | What it does |
|--------|---------|--------------|
| `--mad-counts` | 5 | Remove cells whose total counts are more than this many MADs from the median |
| `--mad-genes` | 5 | Same, for the number of detected genes |
| `--mad-mt` | 3 | Same, for the mitochondrial percentage |
| `--mt-threshold` | 8 | Also remove cells above this mitochondrial percentage |
| `--min-cells` | 20 | Remove genes detected in fewer cells than this |
| `--mt-pattern` | `mt-,MT-` | Prefixes of mitochondrial genes (mouse and human) |

Smaller numbers of MADs are stricter. Suggest changes when they apply:
- Tissues with naturally high mitochondrial content (heart, muscle, kidney): raise `--mt-threshold`.
- Rare cell types of interest: lower `--min-cells`, so their marker genes are kept.

### 3. Run

```bash
DATA_DIR=/path/to/data          # host folder with the input
cp scripts/run_qc.py "$DATA_DIR/"   # path relative to this skill's folder

podman run --rm -v "$DATA_DIR":/data --entrypoint python3 \
  dnalinux/single-cell-rna-qc:1.0.1 /data/run_qc.py \
  --input /data/filtered_feature_bc_matrix.h5 \
  --sample sampleA --output-dir /data/sampleA_qc
```

With 10x features/barcodes/matrix files and changed thresholds:

```bash
podman run --rm -v "$DATA_DIR":/data --entrypoint python3 \
  dnalinux/single-cell-rna-qc:1.0.1 /data/run_qc.py \
  --features /data/GSM5821748_con_features.tsv.gz \
  --barcodes /data/GSM5821748_con_barcodes.tsv.gz \
  --matrix /data/GSM5821748_con_matrix.mtx.gz \
  --sample control --output-dir /data/control_qc \
  --mt-threshold 10 --min-cells 10
```

### 4. Review with the user

Report cells and genes before and after, and the limits printed in the log (`Bounds`). Look at the plots before going on:

| Output | Content |
|--------|---------|
| `<sample>_filtered.h5ad` | Cells and genes that passed: use this downstream |
| `<sample>_with_qc.h5ad` | All cells, with metrics and `pass_qc` in `obs` |
| `qc_metrics_before_filtering.png` | Distributions before filtering |
| `qc_filtering_thresholds.png` | The limits over the distributions |
| `qc_metrics_after_filtering.png` | Distributions after filtering |

The filtered matrix still has raw counts. Doublet detection and normalization come next.

## Pitfalls

**`No method registered for writing <class 'pandas.arrays.StringArray'>`:**
Image 1.0.0 was used. It draws the plots and then fails, leaving an incomplete `_filtered.h5ad`. Delete that file and use image 1.0.1.

**`most barcodes are probably empty droplets`:**
The input is a raw matrix. Without this check the median would describe empty droplets, and the real cells would be removed as outliers. Use the filtered matrix.

**`WARNING: no gene name starts with ...`:**
Mitochondrial filtering did nothing. Either the genes are Ensembl IDs instead of symbols, the prefix is for another species, or mitochondrial genes were already removed.

**`--mt-pattern "^MT-"` is refused:**
The option takes plain prefixes separated by commas, not regular expressions, although the image's own help shows one.

**A lower limit in `Bounds` is negative:**
The dataset varies so much that no cell is removed for having too few counts or genes. Tell the user, and look at the low end of the plots. A smaller `--mad-counts` or `--mad-genes` raises the limit, but also lowers the upper one.

**Many cells removed for mitochondrial content although below `--mt-threshold`:**
Cells must pass both limits. If mitochondrial content varies little, 3 MADs is a narrow range, on both sides of the median. Check `Bounds` in the log and raise `--mad-mt` if needed.

## Verification

```bash
podman run --rm -v "$DATA_DIR":/data --entrypoint python3 \
  dnalinux/single-cell-rna-qc:1.0.1 -c '
import anndata as ad
f = ad.read_h5ad("/data/sampleA_qc/sampleA_filtered.h5ad")
q = ad.read_h5ad("/data/sampleA_qc/sampleA_with_qc.h5ad")
assert 0 < f.n_obs == int(q.obs["pass_qc"].sum())
print("PASS:", f.n_obs, "of", q.n_obs, "cells;", f.n_vars, "of", q.n_vars, "genes")'
```

## Citation

Wolf FA, Angerer P, Theis FJ. SCANPY: large-scale single-cell gene expression data analysis. *Genome Biology* 2018;19:15. doi:10.1186/s13059-017-1382-0

Heumos L, Schaar AC, Lance C, et al. Best practices for single-cell analysis across modalities. *Nature Reviews Genetics* 2023;24:550-572. doi:10.1038/s41576-023-00586-w
