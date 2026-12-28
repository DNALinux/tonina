---
name: spades
description: De novo genome assembly from short and long reads for bacteria, small eukaryotes, and metagenomes
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, assembly, genomics, de-novo, bacteria, metagenomics]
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

# SPAdes Genome Assembly

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

SPAdes is a de novo genome assembler designed for bacterial and small eukaryotic genomes. It handles Illumina short reads, PacBio/Nanopore long reads, and supports specialized modes for single-cell, metagenomic, plasmid, and transcriptome assembly.

## When to Use

**Primary use cases:**
- Bacterial and archaeal genome assembly (primary use case)
- Small eukaryotic genomes (fungi, protists) — not suitable for large genomes (human, plant)
- Single-cell genomics (SC-SPAdes mode for MDA-amplified DNA)
- Metagenomics (metaSPAdes with `--meta`)
- Plasmid assembly (plasmidSPAdes with `--plasmid`)
- RNA-Seq transcriptome assembly (rnaSPAdes with `rnaspades.py`)

**Input types:**
- Illumina paired-end reads (most common)
- Illumina mate-pair reads (for larger insert sizes)
- Single-end reads
- PacBio/Oxford Nanopore reads (hybrid assembly with Illumina)

**Not suitable for:**
- Large eukaryotic genomes (human, plant) — memory and time prohibitive
- Resequencing projects — use BWA-MEM alignment instead

## Procedure

### 1. Basic paired-end assembly

Most common use case with standard Illumina paired-end reads:

```bash
podman run --network=none -v $(pwd):/ftmp dnalinux/spades:4.2.0-src spades.py \
  -1 /ftmp/reads_R1.fastq.gz \
  -2 /ftmp/reads_R2.fastq.gz \
  -o /ftmp/output_directory
```

**Flags:**
- `-1` — Forward reads
- `-2` — Reverse reads
- `-o` — Output directory (required)

### 2. Multiple libraries with different insert sizes

Use both paired-end and mate-pair libraries for better scaffolding:

```bash
podman run --network=none -v $(pwd):/ftmp dnalinux/spades:4.2.0-src spades.py \
  --pe1-1 /ftmp/pe_reads_R1.fastq.gz --pe1-2 /ftmp/pe_reads_R2.fastq.gz \
  --mp1-1 /ftmp/mp_reads_R1.fastq.gz --mp1-2 /ftmp/mp_reads_R2.fastq.gz \
  -o /ftmp/output_directory
```

**Flags:**
- `--pe1-1/--pe1-2` — Paired-end library
- `--mp1-1/--mp1-2` — Mate-pair library (larger insert size)
- Add more libraries with `pe2`, `mp2`, etc.

### 3. Single-cell genome assembly

For single-cell sequencing data with MDA bias correction:

```bash
podman run --network=none -v $(pwd):/ftmp dnalinux/spades:4.2.0-src spades.py \
  --sc \
  -1 /ftmp/sc_reads_R1.fastq.gz \
  -2 /ftmp/sc_reads_R2.fastq.gz \
  -o /ftmp/sc_output
```

**Flag:** `--sc` activates single-cell mode with special error correction for MDA amplification artifacts.

### 4. Hybrid assembly with long reads

Combining Illumina short reads with PacBio or Nanopore long reads:

**PacBio:**
```bash
podman run --network=none -v $(pwd):/ftmp dnalinux/spades:4.2.0-src spades.py \
  -1 /ftmp/illumina_R1.fastq.gz -2 /ftmp/illumina_R2.fastq.gz \
  --pacbio /ftmp/pacbio_reads.fastq.gz \
  -o /ftmp/hybrid_output
```

**Nanopore:**
```bash
podman run --network=none -v $(pwd):/ftmp dnalinux/spades:4.2.0-src spades.py \
  -1 /ftmp/illumina_R1.fastq.gz -2 /ftmp/illumina_R2.fastq.gz \
  --nanopore /ftmp/nanopore_reads.fastq.gz \
  -o /ftmp/hybrid_output
```

**Note:** For PacBio HiFi/CCS reads, also pass `--only-assembler`.

### 5. Bacterial isolate assembly (recommended)

For high-coverage bacterial isolates, use `--isolate` mode:

```bash
podman run --network=none -v $(pwd):/ftmp dnalinux/spades:4.2.0-src spades.py \
  -1 /ftmp/reads_R1.fastq.gz -2 /ftmp/reads_R2.fastq.gz \
  -o /ftmp/output_directory \
  -t 16 \
  -m 64 \
  --isolate
```

**Flags:**
- `-t 16` — Use 16 threads (SPAdes defaults to 16 if available)
- `-m 64` — Peak memory budget in GB (SPAdes aborts if it estimates needing more)
- `--isolate` — Recommended for high-coverage bacterial isolates

## Pitfalls

**Use `--isolate` for high-coverage isolates:**
For isolate and multi-cell data, prefer `--isolate`. `--careful` reduces mismatches and short indels but is not a substitute for it.

**Memory estimation is strict:**
`-m` is not an OS-level cap — SPAdes will abort if it estimates it needs more memory than specified. Set conservatively for large datasets.

**Output directory must not exist:**
SPAdes fails if the output directory already exists. Delete or rename before re-running.

**`--test` and `-o` are mutually exclusive:**
`spades.py --test -o <dir>` fails with "== Error ==  you cannot specify -o and --test simultaneously". Use `--test` alone (writes to its own directory) or real input reads with `-o`.

**Large genomes are impractical:**
SPAdes is not designed for large eukaryotic genomes. Attempting human or plant genome assembly will consume excessive memory and time.

## Verification

All results are written to the directory passed to `-o`:

**Key output files:**
- `contigs.fasta` — Assembled contigs
- `scaffolds.fasta` — Scaffolds built from contigs (usually the main result)
- `assembly_graph.fastg` / `assembly_graph_with_scaffolds.gfa` — Assembly graph for visualization (e.g., Bandage)
- `spades.log` — Full run log with version and runtime

Quick validation:
```bash
# Count contigs/scaffolds
grep -c "^>" output_directory/scaffolds.fasta

# Get assembly statistics (if quast is available)
quast.py output_directory/scaffolds.fasta -o quast_report

# Check log for completion
tail -20 output_directory/spades.log
```

## Key Parameters

### Input
| Flag | Description |
|------|-------------|
| `-1 FILE` | Forward reads (R1) |
| `-2 FILE` | Reverse reads (R2) |
| `--pacbio FILE` | PacBio CLR reads |
| `--nanopore FILE` | Oxford Nanopore reads |
| `--pe1-1/--pe1-2` | Paired-end library 1 |
| `--mp1-1/--mp1-2` | Mate-pair library 1 |

### Mode Selection
| Flag | Description |
|------|-------------|
| `--isolate` | High-coverage bacterial isolates (recommended) |
| `--sc` | Single-cell MDA-amplified DNA |
| `--meta` | Metagenomic assembly |
| `--plasmid` | Plasmid assembly |
| `--rna` | Transcriptome assembly (use `rnaspades.py`) |

### Resource Control
| Flag | Description |
|------|-------------|
| `-t N` | Number of threads (default 16) |
| `-m N` | Memory limit in GB |
| `-k LIST` | K-mer sizes (default auto) |

### Assembly Options
| Flag | Description |
|------|-------------|
| `--cov-cutoff auto` | Automatic coverage cutoff for filtering contaminants |
| `--only-assembler` | Skip read error correction (for HiFi reads) |

## Citation

Prjibelski, A., Antipov, D., Meleshko, D., Lapidus, A. and Korobeynikov, A., 2020. Using SPAdes de novo assembler. Current protocols in bioinformatics, 70(1), p.e102. doi.org/10.1002/cpbi.102
