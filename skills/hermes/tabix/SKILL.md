---
name: tabix
description: Index and query TAB-delimited genome position files for fast region retrieval
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, indexing, genomics, vcf, bed, gff]
    category: bioinformatics
    requires_toolsets: [terminal]
---


## In Tonina

Tonina chat exposes the workspace through DNALinux MCP tools, not a host
terminal. Do not ask the user to run these shell commands or provide host paths.
Use `/workspace/...` paths with `list_files`, `read_text_file`, and
`write_text_file`; use `fetch_url_text` and `download_url` for public URLs; and
use `propose_analysis` when a catalog tool covers the analysis. If the commands
above require tools that are not available in this session, explain the
limitation rather than simulating execution.

# Tabix - Genome Position File Indexer

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Tabix indexes bgzipped TAB-delimited genome position files (BED, GFF, VCF, SAM) and enables fast retrieval of data lines overlapping specified genomic regions.

## When to Use

**Appropriate scenarios:**
- Need fast region-based queries on large genomic files
- Preparing VCF/BED/GFF files for visualization tools (IGV, UCSC Browser)
- Creating indexes for downstream tools that require them

**Input requirements:**
- File must be **position sorted**
- File must be **compressed with bgzip** (not gzip)
- Standard formats (VCF, BED, GFF, SAM) are auto-detected

**Not suitable for:**
- Unsorted files → Sort first
- Standard gzip-compressed files → Use bgzip instead

**If no region was specified by the user:**
Run `tabix -l <file>` (or `tabix --list-chroms <file>` once the index exists) to list the
available sequence names, then ask the user which chromosome and range to query.

## Procedure

### 1. Index a file

Create an index file for fast region retrieval:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/tabix \
  tabix \
  --force \
  --threads $(nproc) \
  file.vcf.gz
```

**Output:** `file.vcf.gz.tbi` (or `.csi` if using `--csi`)

**Flags:**
- `--force` — Overwrite existing index
- `--threads` — Number of threads (default 0)

### 2. Query by region

Retrieve data lines overlapping a genomic region:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/tabix \
  tabix \
  file.vcf.gz \
  chr1:1000000-2000000
```

**Region format:** `chr:begin-end` (1-based, inclusive)

Strip commas from coordinates before building the command (e.g. `chr1:10,000,000-20,000,000`
becomes `chr1:10000000-20000000`), otherwise the command breaks.

Multiple regions (space-separated):
```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/tabix \
  tabix \
  file.vcf.gz \
  chr1 chr2:500-1500 chr3
```

### 3. List chromosomes

Show available sequences in the index:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/tabix \
  tabix \
  --list-chroms \
  file.vcf.gz
```

### 4. Query with header

Include header lines in output:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/tabix \
  tabix \
  --print-header \
  file.vcf.gz \
  chr1:1000000-2000000
```

## Pitfalls

**File must be bgzipped:**
Standard gzip produces files tabix cannot read. Use `bgzip` from samtools/htslib:
```bash
bgzip file.bed
```

**File must be sorted:**
Tabix requires position-sorted files. Sort before bgzipping:
```bash
sort -k1,1 -k2,2n file.bed | bgzip > file.bed.gz
```

**Non-standard formats need explicit -p:**
For files that aren't standard VCF/BED/GFF/SAM, specify format:
```bash
tabix -p bed custom_file.gz
```

**Column specifiers for non-standard files:**
If the file is not a standard VCF/BED/GFF/SAM file — or it has extra columns before the
position columns — you must specify `-p` and optionally `-s` (sequence name column), `-b`
(start column) and `-e` (end column). Without this, tabix may create a broken index while
exiting with code 0:
```bash
tabix -p bed -s 1 -b 2 -e 3 custom_file.gz
```

**Positions exceeding 512 Mbp:**
Use `--csi` index instead of default TBI for genomes with very long chromosomes:
```bash
tabix --csi file.vcf.gz
```

## Verification

Successful indexing produces:
- `.tbi` or `.csi` index file alongside the data file

Quick validation:
```bash
# Check index exists
ls -l file.vcf.gz.tbi

# List chromosomes
tabix --list-chroms file.vcf.gz

# Query a known region
tabix file.vcf.gz chr1:1-1000 | head -5
```

## Key Parameters

### Indexing
| Flag | Description |
|------|-------------|
| `--force` | Overwrite existing index |
| `--threads N` | Number of threads |
| `--preset FORMAT` | Input format: vcf, bed, gff, sam |
| `--csi` | Use CSI index (for large positions) |
| `-p FORMAT` | Same as --preset |

### Querying
| Flag | Description |
|------|-------------|
| `--list-chroms` | List sequence names |
| `--print-header` | Include header in output |
| Region format | `chr:begin-end` (1-based, inclusive) |

## Citation

Li, Heng (2011). Tabix: fast retrieval of sequence features from generic TAB-delimited files. Bioinformatics 27(5): 718–719. doi:10.1093/bioinformatics/btq671
