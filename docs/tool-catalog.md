# Tool catalog and executable operations

The catalog is the server-owned execution contract. A plan may reference only
an `Available` catalog version; the server resolves the image digest, slots,
parameters, output paths, and validation. Skills under `skills/hermes/` remain
agent guidance and are not executed directly. Seurat's R scripts are reviewed
copies vendored in `backend/apps/runs/seurat_scripts/` and are executed as a
catalog adapter, not as arbitrary skill code.

Current fixture: `tool-catalog/tools.yaml`, revision `2027.01.01-2`
(13 tools, 48 runnable versions).

## Catalog contents

| Tool | Versions / operations | Inputs | Outputs |
|------|-----------------------|--------|---------|
| FastQC 0.12.1 | `fastqc` | FASTQ (`reads`) | HTML + ZIP reports |
| fastp 1.3.3 | `fastp` | paired FASTQ | trimmed FASTQ, JSON, HTML |
| BWA 0.7.17 | `index`, `mem` | reference, reads, index | BWA index, SAM |
| samtools 1.20 | `sort`, `index` | SAM/BAM | BAM, BAI |
| SPAdes 4.2.0 | `spades` | paired FASTQ | contigs, scaffolds |
| Biopython 1.89 | `stats`, `convert`, `seq-utils`, `translate`, `align`, `tree`, `tree-report`, `protein-properties`, `tree-compare`, `consensus-tree`, `codon-usage`, `contacts`, `pdb`, `restriction`, `motifs`, `entrez-search`, `entrez-fetch`, `blast` | sequence/alignment/structure/tree files; NCBI parameters | statistics/metrics/alignment/structure/motif/restriction/BLAST JSON, converted files, translated FASTA, Newick tree + ASCII, fetched record |
| pyDOCK 0.9.0 | `blastermaster`, `ligand-build`, `dock`, `score`, `zinc-query` | receptor/ligand PDB, `.smi`, dockfiles, DB2 ligands, pose mol2; ZINC filters | dockfiles + visualization, `.db2.gz`, docking scores/poses/progress, pose scores CSV, ZINC22 bundle list |
| Protein Figure 1.0.0 | `render`, `highlight` | PDB/mmCIF structure; PyMOL selections | rendered PNG figure |
| GEO | `download` | GSM accession | all `.gz` supplementary files |
| Seurat | `load-qc`, `normalize-hvg`, `hvg-report`, `integrate-rpca`, `cluster`, `annotate` | 10x trio + manifest; chained `.rds` | QC/normalized/integrated/clustered/annotated `.rds`, tables, plots |
| Single-Cell RNA QC 1.0.1 | `h5`, `10x-mtx` | `.h5ad` or 10x `.h5`; or 10x trio | filtered and annotated `.h5ad`, three QC plots |
| SRA Toolkit 3.2.1 | `prefetch`, `fasterq-paired`, `fasterq-single` | accession; optional local `.sra` | `.sra` archive, uncompressed FASTQ |
| via-align 0.3.1 | `align`, `superpose`, `search`, `all-vs-all` | PDB/mmCIF structures (plain or `.gz`) | alignment/hit TSV, superposed PDB |

## Biopython operations

All Biopython versions use `dnalinux/biopython:1.89-pip`
(`sha256:4bb61b35…`) with Biopython 1.89 at `/biopython/bin/python`.
Local operations run without network; Entrez search/fetch and BLAST declare
`network: true`. The server executes reviewed inline scripts through the
Biopython adapters — arbitrary Python from a workspace is never executed — and
outputs are written under `results/biopython/`.

- `Biopython 1.89` (`stats`) — sequence statistics JSON for one or more
  FASTA/FASTQ files (plain or gzip).
- `Biopython 1.89 (convert)` — converts sequence or alignment files between
  FASTA, FASTQ, GenBank, EMBL, Clustal, PHYLIP, PHYLIP-relaxed, and NEXUS;
  `input_format: auto` detects the input; `output_format` selects the output
  extension. FASTA-to-FASTQ conversion fails because no quality scores exist.
- `Biopython 1.89 (sequence metrics)` — per-sequence GC fraction, molecular
  weight, and (for short nucleotide sequences) nearest-neighbour melting
  temperature JSON for FASTA, FASTQ, GenBank, or EMBL inputs.
- `Biopython 1.89 (translate)` — translates nucleotide sequences to protein
  FASTA with `table` (1–33), `cds`, and `to_stop` options (`cds` and `to_stop`
  cannot both be true).
- `Biopython 1.89 (pairwise alignment)` — `Bio.Align.PairwiseAligner` global
  or local alignment of the first record in `query` and `target`, with
  scoring parameters; output is JSON containing the score and alignment text.
- `Biopython 1.89 (distance tree)` — reads a FASTA, Clustal, PHYLIP, or NEXUS
  alignment and builds a `nj` or `upgma` tree using an `identity` or
  substitution-model distance; outputs a Newick tree and an ASCII rendering.
- `Biopython 1.89 (tree report)` — reads Newick, NEXUS, or phyloXML, reports
  terminal taxa and total branch length, and optionally computes the distance
  between `taxon_a` and `taxon_b`.
- `Biopython 1.89 (protein properties)` — per-protein molecular weight,
  isoelectric point, charge at pH 7, instability index, GRAVY hydrophobicity,
  aromaticity, extinction coefficients, and amino acid counts JSON. Gaps and a
  final stop are removed. A sequence that looks like DNA, or that has letters
  other than the 20 amino acids, gets a `problem` instead of values; the step
  fails when no protein can be calculated.
- `Biopython 1.89 (tree comparison)` — Robinson-Foulds distance (plain and
  normalized) between `tree_a` and `tree_b`, with the groups found in only one
  of them. It detects Newick, NEXUS, or phyloXML, compares the taxa that both
  trees have, lists the others, and ignores branch lengths. `rooted` also
  compares where the root is.
- `Biopython 1.89 (consensus tree)` — combines two or more trees with the same
  taxa, from one or several files, into a majority-rule tree. It keeps the
  groups found in more than half of the trees, or in `min_support_percent` of
  them, and writes Newick with support percentages and mean branch lengths, an
  ASCII rendering, and a JSON report that also lists the groups left out.
  `rooted` treats the root of each tree as real. In a Newick file, each tree
  must start on a new line.
- `Biopython 1.89 (codon usage)` — count, frequency per thousand, fraction among
  synonymous codons, and RSCU of the 64 codons, for FASTA coding sequences or
  the CDS features of GenBank/EMBL files, with a genetic code `table`. Sequences
  with stop codons inside, an incomplete last codon (FASTA only), or a different
  genetic code get a `problem` and are not counted.
- `Biopython 1.89 (structure contacts)` — residues with an atom within
  `distance` (default 5 Å) of each ligand, or of the ones called `ligand`; or,
  with `chain_a` and `chain_b`, the residue pairs in contact between two chains.
  It uses the first model and the coordinates in the file, and ignores water and
  hydrogens. Modified residues that are part of a chain are not ligands. It warns
  when two atoms are closer than 2.2 Å without being bonded, the limit that the
  PDB uses in its own list of close contacts, or closer than 1.7 Å to a metal.
- The tree report, comparison, and consensus tools accept `.nwk`, `.newick`, `.tre`, `.tree`, `.treefile`, `.dnd`,
  `.nex`, `.nexus`, and `.xml`. Tree report reads the file as its `format`
  option says (Newick by default), whatever the extension.
- `Biopython 1.89 (structure report)` — parses PDB/mmCIF structures and reports
  models, chain/residue/atom counts, and optionally the CA–CA distance between
  two residue numbers on one chain.
- `Biopython 1.89 (restriction sites)` — reports 1-based cut positions for a
  comma-separated list of Biopython enzyme names (default `EcoRI`).
- `Biopython 1.89 (motif analysis)` — treats each input file's equal-length
  records as motif instances and reports consensus, degenerate consensus, and
  position counts.
- `Biopython 1.89 (Entrez search)` and `(Entrez fetch)` — NCBI `esearch`
  (PubMed/nucleotide/protein/gene) and `efetch` (GenBank or FASTA output).
  Both require an `email` parameter (NCBI policy); fetch requires an
  `accession`.
- `Biopython 1.89 (BLAST search)` — NCBI web BLAST of the first query record;
  writes a hits JSON (accession, title, E-value, bit score, identity) and can
  fetch top-hit sequences via Entrez when `fetch_hits` is true.

Validation checks format markers for converted files and fetched records, JSON
structure for statistics, metrics, protein properties, alignments, trees, tree
comparisons, consensus trees, codon usage, contacts, structures, motifs,
restriction, Entrez, and BLAST outputs, a Newick terminator for trees, and
FASTA headers for translated proteins.

## pyDOCK operations

All pyDOCK versions use `dnalinux/pydock:0.9.0-pip`
(`sha256:ce10f68a…`), which packages pyDOCK 0.9.0 including UCSF DOCK 3.8
at `/pyDOCK/bin/pydock`. Local operations run without network; ZINC query
declares `network: true`. Outputs live under `results/pydock/`.

- `pyDOCK 0.9.0 (blastermaster)` — prepares receptor grids, matching spheres,
  and `INDOCK` from `receptor` and `ligand` PDB slots. Writes
  `results/pydock/<job_name>/blastermaster_config.yaml`,
  `setup/dockfiles/` contents, and `setup/visualization/` contents.
- `pyDOCK 0.9.0 (ligand build)` — builds a `.db2.gz` ligand library from a
  `.smi` file slot (`SMILES name` per line) or from the `smiles` parameter.
  Parameters: `pH` (default 7.4), `as_is`, `name`, `threads`.
- `pyDOCK 0.9.0 (dock)` — docks `ligands` (`.db2`, `.db2.gz`, `.db2.tgz`, or a
  `.txt` ZINC bundle list) into the `dockfiles` from the blastermaster step.
  Parameters: `output_name`, `threads`, `engine` (`numba` or `fortran`).
  Writes `scores.csv.gz`, `poses.mol2.gz`, and `progress.tsv`.
- `pyDOCK 0.9.0 (score pose)` — scores a placed `.mol2`/`.mol2.gz` pose against
  the dockfiles, optionally using a matching `db2` ligand file. Writes a pose
  scores CSV.
- `pyDOCK 0.9.0 (ZINC query)` — queries ZINC22 bundle URLs with optional
  `in_stock`, `hac_min`/`hac_max`, `logp_min`/`logp_max`, `charge`, `format`,
  `source`, and `refresh` filters; writes `results/pydock/zinc_bundles.txt`,
  which can feed the `ligands` slot of the dock step.

Validation checks the blastermaster settings/config markers, gzip contents of
DB2 libraries and docking scores/poses, CSV headers for docking and pose
scores, progress headers, and ZINC bundle URLs.

## Protein Figure operations

Both Protein Figure versions use `dnalinux/protein-figure-skill:a5208c1`
(`sha256:ca57454c…`, `linux/amd64` only) with PyMOL-PUB and PyMOL 2.5.0.
Rendering runs offline; outputs live under `results/protein_figure/`. The
server executes a reviewed inline PyMOL 2.5.0 script through
`protein-figure python -c`; arbitrary skill or workspace scripts are never
executed.

- `Protein Figure 1.0.0 (render)` — renders the `structure` slot (`.pdb`,
  `.ent`, `.cif`, or `.mmcif`) to `results/protein_figure/<output_name>.png`
  (default 1600×1600 at 300 DPI). Parameters: `output_name`, `style`
  (`cartoon`, `surface`, `cartoon_surface`, `sticks`, `spheres`), `color_by`
  (`chain`, `secondary_structure`, `spectrum`, `b_factor`), `background`
  (`white`, `black`, `transparent`), optional `selection` (PyMOL selection
  narrowing the rendered atoms), `surface_transparency`, `width`, `height`,
  and `dpi`.
- `Protein Figure 1.0.0 (highlight)` — same structure slot and rendering
  options, plus a required `selection` shown as sticks with colored carbons
  (`highlight_color`), an optional `environment_radius` that adds nearby
  residues as gray sticks, and `color_by: gray` for the surrounding structure.
  Writes `results/protein_figure/<output_name>.png`.

Validation checks the PNG signature and IHDR dimensions. The render script
exits with an error when the loaded structure or selection matches zero atoms,
preventing blank figures.

## GEO sample download

`GEO Sample Download 1.1.0` uses `python:3.12-slim`
(`sha256:5b5fe805…`, arm64 + amd64) with network access. The parameter is a
GEO sample accession (`GSM…`).

At plan time the adapter lists
`https://ftp.ncbi.nlm.nih.gov/geo/samples/<prefix>/<GSM>/suppl/` and accepts
only safe `.gz` filenames. Every listed file becomes a declared output under
`data/geo/<GSM>/`, so the plan shows exactly what will be downloaded. At
execution, a reviewed Python downloader fetches those names sequentially with
resume support; paths and the download base are fixed by the server, not by the
agent.

Validation checks the gzip magic and reads the first decompressed bytes. This
is a download operation, not a 10x-specific layout check: samples with dense
tables or extras are downloaded as-is.

To feed Seurat, reference the GEO files in `samples.tsv` with paths relative
to the workspace `data/` directory, for example:

```text
condition	features	barcodes	matrix
Control	geo/GSM5821748/GSM5821748_con_features.tsv.gz	geo/GSM5821748/GSM5821748_con_barcodes.tsv.gz	geo/GSM5821748/GSM5821748_con_matrix.mtx.gz
```

The GEO output group `downloaded_files` can be supplied to the Seurat load
step's `features`, `barcodes`, and `matrix` slots; the manifest decides which
file is which.

## Seurat operations

All Seurat versions use `dnalinux/scrnaseq_r_workflow:1.0.0`
(`sha256:7789d73c…`, arm64 + amd64) and mount the workspace's `data/`
directory at `/data` because the reviewed R scripts use that fixed root.
Outputs therefore live under `data/`, not `results/`; the plan builder permits
`data/` for these adapters.

Workflow order:

1. `Seurat Load + QC 1.2.0` — requires `samples.tsv` plus the 10x
   `features`, `barcodes`, and `matrix` files. The manifest must be
   TAB-separated with `condition`, `features`, `barcodes`, `matrix` columns;
   every referenced file must be declared as a step input. The adapter copies
   the manifest to `data/samples.tsv`.
2. `Seurat Normalize + HVG 1.0.0` — consumes `data/<condition>_qc.rds`.
3. `Seurat HVG Report 1.0.0` — consumes `data/<condition>_norm.rds`.
4. `Seurat Integrate (RPCA) 1.0.0` — consumes `data/<condition>_norm.rds` and
   always performs integration; writes `data/integrated.rds`. The plan approval
   gate is the integration decision.
5. `Seurat Cluster + t-SNE 1.0.0` — consumes `data/integrated.rds`.
6. `Seurat Annotate 1.1.0` — consumes `data/integrated_clustered.rds` and a
   TAB-separated `markers.tsv` with `set`, `gene` columns (built from the
   skill's resolved-tissue reference panel or a custom panel). The adapter
   copies the marker file to `data/markers.tsv`.

Condition names must be filename-safe (letters, digits, dot, dash, underscore).
Parameter defaults follow the skills and are exposed in the catalog schema
(`min_cells`, `min_feat`, QC bounds, normalization/HVG method, PCA dimensions,
resolution grid, marker thresholds, and so on). Heavy steps request 12 GB and
four CPUs; raise these in `tools.yaml` for larger datasets.

### Seurat validation

- `.rds`: serialized RDS header (gzip/bzip2/xz or `X\n`).
- `.png`: PNG magic.
- `.csv`: parsed CSV header checked for the expected columns
  (`gene`, `resolution`/`n_clusters`, `cluster`/`Freq`, or
  `assigned`/`evidence_score`/`flag`).
- `.txt`: non-empty; `sessionInfo_*` must begin with `R version`.
- `sessionInfo_*` and all object/plot/table outputs are registered as artifacts.

## Single-Cell RNA QC operations

Both versions use `dnalinux/single-cell-rna-qc:1.0.1` (`sha256:1ef3836b…`) and run
offline, one sample per step. Outputs go to `results/single_cell_rna_qc/<sample>/`.
The server runs a reviewed script, `backend/apps/runs/scrna_qc_scripts/run_qc.py`
(a copy of the skill's), which calls the QC pipeline packaged in the image. The
script also reads 10x matrix files and refuses raw matrices.

- `Single-Cell RNA QC 1.0.1` (`h5`) — one `.h5ad` or filtered 10x `.h5` file.
- `Single-Cell RNA QC 1.0.1 (10x matrix files)` (`10x-mtx`) — `features`, `barcodes`
  and `matrix` files of one sample, such as those from the GEO download.

Raw 10x matrices are refused, because empty droplets would set the limits.
Validation checks the HDF5 signature of the `.h5ad` files and the PNG plots.

## SRA Toolkit operations

All SRA versions use `dnalinux/sra-toolkit:3.2.1-deb`
(`sha256:25f636f3…`, arm64 + amd64) and require network access. The runtime
uses Podman's `slirp4netns` backend when the catalog version declares
`network: true`.

- `SRA Toolkit Prefetch 3.2.1` — parameter `accession`
  (`SRR…`, `ERR…`, `DRR…`); writes
  `data/sra/<accession>/<accession>.sra`.
- `SRA Toolkit fasterq-dump (paired) 3.2.1` — writes
  `data/sra/<accession>/fastq/<accession>_1.fastq` and `_2.fastq`.
- `SRA Toolkit fasterq-dump (single) 3.2.1` — writes
  `data/sra/<accession>/fastq/<accession>.fastq`.

`fasterq-dump` accepts an optional `sra_archive` slot (typically the prefetch
output). When omitted, it downloads the accession directly. Choose the paired
or single version to match the run's library layout; the catalog cannot infer
layout from the accession. Outputs are uncompressed, so large runs need
substantial workspace space (the toolkit recommends roughly 10× the final
FASTQ size in scratch space; the adapter creates
`data/sra/<accession>/tmp` for this).

Validation runs `vdb-validate` on `.sra` archives and checks the first FASTQ
record for `.fastq` outputs.

## via-align operations

All via-align versions use `dnalinux/via-align:0.3.1-conda`
(`sha256:656fa47d…`, amd64) with no network access. Inputs must be PDB or
mmCIF files (`.pdb`, `.ent`, `.cif`, `.mmcif`), plain or gzip-compressed. The
adapter copies inputs into `results/via_align/staging/` with their original
safe basenames so result rows keep meaningful structure and chain labels
(`1mbo_A`, `1ash_A`), and runs via-align at `/workspace` with `--alignment
--residues` so saved TSVs include the aligned sequences and residue pairs.

- `via-align Pairwise Alignment 0.3.1` — slots `query` and `target`; optional
  `query_chain` / `target_chain`, `input_kind` (or per-side `query_kind` /
  `target_kind`), and `threads`. Writes
  `results/via_align/<query>_vs_<target>.tsv`. Pairwise rows have `score` and
  `score_plus_z` as `-` because no search stage runs.
- `via-align Pairwise Superposition 0.3.1` — same inputs and parameters, plus
  `--superpose` and `--matrix`. Writes the alignment table and
  `results/via_align/superposed/<query>_vs_<target>/<query>_<query_chain>+<target>_<target_chain>.pdb`
  (chain labels come from `query_chain`/`target_chain` or the single protein
  chain in each input; structures with multiple protein chains require an
  explicit chain parameter; query as chain A, target as chain B; ligands,
  water, and hydrogens omitted).
- `via-align Folder Search 0.3.1` — slots `query` and `targets` (many); stages
  the target files as a folder and writes
  `results/via_align/<query>_search.tsv`. Parameters include `min_z` (number or
  `off`, default `4`), `min_score`, `max_hits`, `sort`, `exhaustive`, `adjust`,
  `threads`, and structure-kind controls. `min_score` and non-`both` `sort`
  values are rejected with `exhaustive`, matching the CLI. Folder searches pass
  `--no-cache` so no cache is written outside the workspace.
- `via-align All-vs-All 0.3.1` — slot `structures` (many); stages the files as a
  folder and writes `results/via_align/all_vs_all.tsv` with the same hit
  filtering/thread options (except `exhaustive`).

Validation checks the TSV header columns (expected base columns plus
`fit_pairs`/`fit_rmsd`/`rotation`/`shift` for superposition), row width, and
that pairwise operations produce a result row. Folder search and all-vs-all
accept a header-only table when no hits pass the threshold. Superposed PDB
outputs must contain chain A and B `ATOM` records. Structure extensions and
chain identifiers are validated at plan time.

The reusable database commands (`createdb`, `search` against a database,
`createindex`, `extract`) are not exposed by the catalog yet; folder search and
all-vs-all cover local structure sets.

## Not in the catalog

Other skills remain available to the agent as guidance, but they are not
executable until their reviewed adapter and catalog entry exist.
