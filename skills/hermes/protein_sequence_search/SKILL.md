---
name: protein_sequence_search
description: Align and search protein sequences using MMseqs2, EBI BLAST and Clustal Omega, using the science-api container
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, protein, sequence, alignment, blast, mmseqs2, clustalo, homology, api]
    category: bioinformatics
    requires_toolsets: [terminal]
    envVars:
    - name: USER_EMAIL
      required: false
      description: Email identifying the caller to the EBI sequence services. The EBI job-submission endpoints reject requests without one.
---


## In Tonina

Tonina chat exposes the workspace through DNALinux MCP tools, not a host
terminal. Do not ask the user to run these shell commands or provide host paths.
Use `/workspace/...` paths with `list_files`, `read_text_file`, and
`write_text_file`; use `fetch_url_text` and `download_url` for public URLs; and
use `propose_analysis` when a catalog tool covers the analysis. If the commands
above require tools that are not available in this session, explain the
limitation rather than simulating execution.

# Protein Sequence Search

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Three ways to relate a protein sequence to others:

- **MMseqs2** via the ColabFold API — fast homology search across UniRef and UniProtKB, the usual first choice
- **BLAST** via the EBI NCBI BLAST service — the slower, more sensitive fallback, and the only one that can search environmental and taxonomic databases
- **Clustal Omega** via the EBI MSA service — multiple sequence alignment of a set of sequences

The container `dnalinux/science-api:1.4.0` carries all three clients. They call public services, so the container needs internet access.

## When to Use

- **Finding homologs of an unknown sequence** — MMseqs2 first
- **Confirming a hit or searching harder** — BLAST, which is slower but more sensitive
- **Searching environmental or taxonomic databases** — BLAST with `--databases`, since MMseqs2 covers only UniRef and UniProtKB by default
- **Aligning a set of sequences** — Clustal Omega, for a multiple sequence alignment
- **Checking conservation across a family** — align the family members you already have, then read the alignment

Do not use this skill for annotation lookup on a known accession — the `uniprot_database` skill covers that.

## Choosing a Tool

| Need | Use |
|---|---|
| Fast homology search | MMseqs2 |
| Sensitive search, or non-UniProt databases | BLAST |
| Multiple sequence alignment | Clustal Omega |

MMseqs2 is dramatically faster than BLAST and usually finds the same homologs. Reach for BLAST when MMseqs2 returns nothing, or when you need the `mgnify`/environmental database.

## Procedure

### 1. MMseqs2 — homology search

The query is a FASTA file or a raw sequence string:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/protein_sequence_similarity_search/scripts/mmseqs2_search.py \
  /ftmp/query.fasta -o /ftmp/hits.md
```

Add `--json` to also save the raw hits, and `--include-mgnify` to include the environmental database:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/protein_sequence_similarity_search/scripts/mmseqs2_search.py \
  /ftmp/query.fasta -o /ftmp/hits.md -j /ftmp/hits.json --include-mgnify
```

The Markdown output is a ranked table of hits with identity, E-value, coverage and alignment length.

### 2. BLAST — sensitive search

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/protein_sequence_similarity_search/scripts/uniprot_blast.py \
  /ftmp/query.fasta -o /ftmp/blast.md
```

Restrict the databases searched with `--databases`:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/protein_sequence_similarity_search/scripts/uniprot_blast.py \
  /ftmp/query.fasta -o /ftmp/blast.md --databases uniprotkb,uniprotkb_swissprot
```

### 3. Clustal Omega — multiple sequence alignment

The input FASTA must contain **at least two** sequences:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/protein_sequence_msa/scripts/msa_align.py \
  /ftmp/family.fasta -o /ftmp/alignment.fasta
```

Use `--dry-run` to inspect the request payload without submitting a job.

## Pitfalls

**The EBI job services block some IP addresses.** Both the BLAST and Clustal Omega endpoints enforce EBI's fair-use policy, and a blocked address gets `HTTP Error 400` with the message *"You have been temporarily blocked from submitting new sequence analysis jobs"*. This is per-IP, not a fault of the request. When it happens, use MMseqs2 via ColabFold, which is a different service and unaffected.

**MMseqs2 exits with code 2 on API failure** to signal that the caller should fall back to BLAST. Check the exit code rather than assuming an empty result means no homologs.

**`USER_EMAIL` is required by the EBI services.** Without it the request fails with *"USER_EMAIL environment variable is required"*.

**Clustal Omega needs at least two sequences.** A single-sequence FASTA fails with *"At least 2 sequences required"*.

**The query can be a raw sequence string.** Both MMseqs2 and BLAST accept either a FASTA path or a bare sequence, which avoids writing a file for a one-off query.

**BLAST's `--databases` list is comma-separated.** MMseqs2 searches UniRef and UniProtKB by default; add `--include-mgnify` for environmental hits, and use BLAST for anything else.

**The Markdown output is the primary result.** Add `-j`/`--json` when you need the raw records for parsing.

## Verification

A successful MMseqs2 search ends with a hits table — the file exists and is non-empty:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/protein_sequence_similarity_search/scripts/mmseqs2_search.py \
  /ftmp/query.fasta -o /ftmp/hits.md \
  && tail -5 /ftmp/hits.md
```

A Clustal Omega alignment is a FASTA with one aligned block per sequence, so the first record's header is followed by sequence lines of equal length:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/protein_sequence_msa/scripts/msa_align.py \
  /ftmp/family.fasta -o /ftmp/alignment.fasta \
  && grep -c '^>' /ftmp/alignment.fasta
```

If either command fails, check the message: a fair-use block names itself explicitly, while a missing email names the missing variable.

## Citation

- **ColabFold / MMseqs2** — https://colabfold.com
- **EBI sequence services** — https://www.ebi.ac.uk/about/terms-of-use/ and https://www.ebi.ac.uk/jdispatcher/msa/clustalo
- **EBI BLAST** — https://www.ebi.ac.uk/jdispatcher/sss/ncbiblast

The upstream license and terms-of-use table travels with the image at `/opt/science-skills/SKILL_LICENSES.md`.
