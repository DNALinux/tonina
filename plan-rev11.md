# Project: DNALinux — AI-Powered Bioinformatics Workspace (MVP)

## Revision history

- **rev11** (2026-12-14) — adds a catalog operation for GEO sample downloads.
  1. **GEO is executable.** `GEO Sample Download 1.1.0` uses
     `python:3.12-slim` (`sha256:5b5fe805…`, arm64 + amd64) with network
     access. Parameter `accession` is a validated `GSM…` identifier; no
     arbitrary URL is accepted.
  2. **Outputs are discovered at plan time.** The adapter fetches
     `https://ftp.ncbi.nlm.nih.gov/geo/samples/<prefix>/<GSM>/suppl/`, accepts
     only safe `.gz` filenames, and exposes each as a declared output under
     `data/geo/<GSM>/`. A failed listing fails plan creation; nothing is
     guessed at execution time.
  3. **Execution uses a reviewed downloader.** The container runs a server-owned
     Python script, restricted to the fixed NCBI GEO base, that downloads only
     the planned names sequentially and resumes `.part` files. No shell is used.
  4. **Validation is gzip-aware.** Every output is checked for gzip magic and a
     readable decompressed prefix, then registered as an artifact.
  5. **Seurat integration is explicit.** The GEO output group
     `downloaded_files` can feed the Seurat load step's feature/barcode/matrix
     slots, while `samples.tsv` records the relative paths (for example
     `geo/GSM5821748/GSM5821748_con_features.tsv.gz`). A test covers the
     GEO→Seurat plan.
  6. **Verification.** A real GEO→Seurat run downloaded the three
     `GSM5821748` supplementary files (71 MB matrix), validated them, loaded
     the 10x matrix, and completed QC on 4,588 of 8,647 cells, registering five
     artifacts. The full backend suite (117 tests) and frontend suite (15
     tests) pass.
  7. **Catalog revision** is `2026.12.14-2` (9 tools, 18 runnable versions).
  8. **Limits.** Only processed supplementary `.gz` files are downloaded; raw
     reads still come from SRA Toolkit. The listing is not cached. NCBI
     availability is required at plan time and during the download.
