# Seurat Skills Workflow Path

The repo has six Seurat skills under `skills/hermes/`. They map to one sequential scRNA-seq workflow (Actions 1–10), with one optional side branch (`seurat-hvg-report`).

## Suggested order

| # | Skill | Workflow actions | Required input | Output |
|---|-------|------------------|----------------|--------|
| 1 | `seurat_load_qc` | 1–3 | Host data dir containing one 10x trio per condition (`features.tsv.gz`, `barcodes.tsv.gz`, `matrix.mtx.gz`) + `samples.tsv` (`condition`, `features`, `barcodes`, `matrix`) + companion `actions_1_to_3.R`. Optional overrides: `MIN_CELLS`, `MIN_FEAT`, `QC_MIN_GENES`, `QC_MAX_GENES`, `QC_MAX_MITO`, `MT_PATTERN`. | `<condition>_qc.rds` per condition (QC'd Seurat object, pre-normalization, `condition` and `percent.mito` metadata), `sessionInfo_qc.txt`. |
| 2 | `seurat_normalize_hvg` | 4–5 | `<condition>_qc.rds` from skill 1 + same `samples.tsv` + `actions_4_to_5.R`. Optional overrides: `NORM_METHOD`, `SCALE_FACTOR`, `HVG_METHOD`, `NFEATURES`. | `<condition>_norm.rds` per condition (`data` layer = LogNormalize; `VariableFeatures` set to top `NFEATURES` HVGs), `sessionInfo_norm.txt`. |
| 3 | `seurat_hvg_report` *(optional)* | Action 5 reporting | `<condition>_norm.rds` from skill 2 + `samples.tsv` + `action_5_hvg_report.R`. Optional: `TOP_N_LABELS`, `PLOT_DPI`. | `<condition>_hvgs.csv` (ranked VST stats), `<condition>_vfplot.png`, `<condition>_vfplot_labeled.png`, `hvg_membership.csv` (shared vs condition-unique HVGs). Purely reporting — nothing downstream consumes it. |
| 4 | `seurat_integrate_rpca` | 6–7 | `<condition>_norm.rds` from skill 2 + `samples.tsv` + `action_6_7_integrate.R`. Gate overrides: `RUN_INTEGRATION` (`yes`/`no`), `NFEATURES_INT`, `NPCS`, `RPCA_DIMS`, `K_ANCHOR`. | `integration_features.txt`; per condition: `<condition>_elbow.png`, `<condition>_prepped.rds`; plus `integrated.rds` only when `RUN_INTEGRATION=yes`; `sessionInfo_integrate.txt`. |
| 5 | `seurat_cluster` | 8–9 | `integrated.rds` from skill 4 (`RUN_INTEGRATION=yes`) + `action_8_9_cluster.R`. Gate overrides: `NPCS`, `CLUSTER_DIMS`, `RES_GRID`, `TARGET_CLUSTERS`, `TSNE_DIMS`, `TSNE_PERPLEXITY`. | `integrated_clustered.rds` (scaled integrated assay, `pca` and `tsne` reductions, SNN graph, `integrated_snn_res*` metadata, `seurat_clusters`), `integrated_elbow.png`, `tsne_clusters.png`, `tsne_condition.png`, `resolution_scan.csv`, `cluster_sizes.csv`, `sessionInfo_cluster.txt`. |
| 6 | `seurat_annotate` | 10 | `integrated_clustered.rds` from skill 5 + `markers.tsv` (`set`, `gene` columns) + `action_10_annotate.R`. Gate overrides: `MIN_MARKERS`, `NBIN`, `SCORE_SEED`. | `integrated_annotated.rds` (adds `celltype_11` factor and module scores), `celltype_evidence.csv` (per-cluster scoring evidence, weak/conflicting flags), `tsne_celltypes.png`, `sessionInfo_annotate.txt`. |

## Action numbering

The Action numbers are step labels from the reference scRNA-seq workflow that these skills reproduce — not built-in Seurat concepts. Each number maps to one concrete Seurat operation in the companion R scripts (see Workflow 8 in `docs/workflows.md`):

| Action | Seurat operation | Skill |
|--------|------------------|-------|
| 1 | Load processed 10x matrix (`Read10X`) | `seurat_load_qc` |
| 2 | `CreateSeuratObject` + import filters (`min.cells`, `min.features`) + condition metadata | `seurat_load_qc` |
| 3 | Cell-level QC (nFeature_RNA floor/ceiling, `percent.mito`) and save `<condition>_qc.rds` | `seurat_load_qc` |
| 4 | `NormalizeData` (LogNormalize, scale factor 10,000) | `seurat_normalize_hvg` |
| 5 | `FindVariableFeatures` (VST), `nfeatures` per sample; `seurat_hvg_report` only reports this action's result | `seurat_normalize_hvg` |
| 6 | `SelectIntegrationFeatures` + per-sample `ScaleData` / `RunPCA` | `seurat_integrate_rpca` |
| 7 | RPCA integration: `FindIntegrationAnchors` + `IntegrateData` (skippable via `RUN_INTEGRATION=no`) | `seurat_integrate_rpca` |
| 8 | `ScaleData` + `RunPCA` on the integrated assay + `FindNeighbors` (latent space + SNN graph) | `seurat_cluster` |
| 9 | Resolution scan toward `TARGET_CLUSTERS`, final `FindClusters`, `RunTSNE` | `seurat_cluster` |
| 10 | `AddModuleScore` per marker set, then assign cluster labels by max mean score | `seurat_annotate` |

## Flow summary

```
10x data
   ↓
seurat-load-qc ──► *_qc.rds
   ↓
seurat-normalize-hvg ──► *_norm.rds ──(optional)──► seurat-hvg-report (CSVs + PNGs)
   ↓
seurat-integrate-rpca ──► integrated.rds (+ features/elbow/prepped)
   ↓
seurat-cluster ──► integrated_clustered.rds (+ plots/CSVs)
   ↓
seurat-annotate ──► integrated_annotated.rds (+ evidence CSV, tSNE plot)
```

Key sequencing notes:

- **Hvg-report is a side branch.** It reads `*_norm.rds` and produces only report artifacts; integration can run right after `seurat-normalize-hvg` with or without it.
- **Integration is a gate.** Choosing `RUN_INTEGRATION=no` in skill 4 yields per-sample `_prepped.rds` files only, and `seurat_cluster` cannot consume those — the chain stops there unless you deliberately want the unintegrated path.
- **Every skill has a required user-confirmation gate** for its study parameters before the Docker run.
- **One manifest (`samples.tsv`) is reused** down the chain through skills 1–4; skills 5–6 key off the `.rds` files instead. `markers.tsv` is an additional input created at skill 6.
- A typical upstream step before skill 1 is `geo-gsm-download` (fetches the 10x files), which is not one of the Seurat skills.
