---
name: variant_databases
description: Query human variant data from gnomAD, ClinVar and dbSNP using the science-api container, for allele frequencies, clinical significance and variant records
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, variant, gnomad, clinvar, dbsnp, genetics, population-frequency, clinical-significance, api]
    category: bioinformatics
    requires_toolsets: [terminal]
    envVars:
    - name: NCBI_API_KEY
      required: false
      description: NCBI API key. Raises the ClinVar and dbSNP rate limits above the default.
    - name: NCBI_EMAIL
      required: false
      description: Email identifying the caller to NCBI. Required by NCBI policy for Entrez calls.
    - name: NCBI_TOOL
      required: false
      description: Tool name identifying the caller to NCBI.
---


## In Tonina

Tonina chat exposes the workspace through DNALinux MCP tools, not a host
terminal. Do not ask the user to run these shell commands or provide host paths.
Use `/workspace/...` paths with `list_files`, `read_text_file`, and
`write_text_file`; use `fetch_url_text` and `download_url` for public URLs; and
use `propose_analysis` when a catalog tool covers the analysis. If the commands
above require tools that are not available in this session, explain the
limitation rather than simulating execution.

# Variant Databases

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Three complementary sources of human variant data, in one skill:

- **gnomAD** — allele frequencies and gene constraint across large population cohorts
- **ClinVar** — clinical significance assertions, review status and associated conditions
- **dbSNP** — reference SNP records, HGVS expressions and coordinate mappings

The container `dnalinux/science-api:1.4.0` carries the client script for each. gnomAD and dbSNP talk to their own APIs; ClinVar goes through NCBI Entrez, so it needs the NCBI credentials and its rate limits.

## When to Use

- **How common is this variant?** — gnomAD allele frequency, to classify a variant as rare or common
- **What is the clinical significance?** — ClinVar, for pathogenicity assertions, review stars and associated phenotypes
- **What is this rsID?** — dbSNP, for the reference record and its HGVS expressions
- **Converting between representations** — dbSNP, to map rsIDs to coordinates, HGVS or VCF-style positions
- **Is this gene under selection?** — gnomAD gene constraint (pLI and LOEUF)
- **Finding variants in a region** — gnomAD by gene or coordinates, dbSNP by chromosomal region, ClinVar by Entrez query

Do not use this skill for sequencing data or variant calling — it queries databases of already-known variants, it does not call new ones.

## Choosing a Source

| Question | Use |
|---|---|
| Population frequency, constraint | gnomAD |
| Pathogenicity, review status, conditions | ClinVar |
| rsID record, HGVS, coordinate mapping | dbSNP |

A single variant often needs more than one: ClinVar for what it means clinically, gnomAD for how common it is.

## Procedure

### 1. gnomAD — allele frequency

By rsID:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gnomad_database/scripts/get_variant_frequency.py \
  --rsid rs268 --output /ftmp/gnomad_freq.json
```

Or by explicit variant ID in `chrom-pos-ref-alt` form:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gnomad_database/scripts/get_variant_frequency.py \
  --variant_id "8-19956018-A-G" --output /ftmp/gnomad_freq.json
```

The response nests the record under `data.variant`, with per-cohort frequencies under `genome`, `exome` and `joint`, and the matching identifiers under `rsids`.

### 2. gnomAD — gene constraint

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gnomad_database/scripts/get_gene_constraint.py \
  --gene PCSK9 --output /ftmp/constraint.json
```

Constraint metrics (pLI, LOEUF, o/e ratios) say how intolerant a gene is of loss-of-function variation — useful when prioritising candidate genes. The record nests under `data.gene`, with the metrics in `gnomad_constraint`.

### 3. gnomAD — search variants in a gene or region

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gnomad_database/scripts/search_variants.py \
  --gene PCSK9 --consequence pLoF --output /ftmp/pcsk9_variants.json
```

Or by region, with `--chrom`, `--start` and `--end`.

### 4. ClinVar — search and summarize

`clinvar_api.py` takes an Entrez query:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/clinvar_database/scripts/clinvar_api.py \
  search --query "BRCA1[gene]" --retmax 20 --output /ftmp/clinvar_ids.json
```

The response holds `variant_ids` along with `fetched_count` and `total_count`.

Then summarize those variant IDs for clinical significance, review status and phenotypes — the IDs are passed explicitly:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/clinvar_database/scripts/clinvar_api.py \
  summary --variant_ids 5042465 5042298 --output /ftmp/clinvar_summary.json
```

Other subcommands: `count` (how many variants match, without fetching records) and `evidence` (supporting evidence for specific IDs).

### 5. dbSNP — variant record

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/dbsnp_database/scripts/dbsnp_cli.py \
  get-variant 268 --output /ftmp/rs268.json
```

The rsID may be given with or without the `rs` prefix. `--assembly` selects the RefSeq assembly (default GRCh38).

The abbreviated output is the default because the full payload is large. Add `--full` only when you need fields the abbreviated form omits — submission history, HGVS across all transcripts, or detailed population allele breakdowns.

### 6. dbSNP — resolve between representations

The rsID is positional:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/dbsnp_database/scripts/dbsnp_cli.py \
  resolve-rsid rs268 --output /ftmp/coordinates.json
```

As is the HGVS expression:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/dbsnp_database/scripts/dbsnp_cli.py \
  resolve-hgvs "NC_000008.11:g.19956018A>G" --output /ftmp/from_hgvs.json
```

The response holds `rsid`, `assembly` and `placements`.

Other subcommands, all positional: `resolve-variant <chrom> <pos> <ref> <alts>` (rsIDs from VCF-style coordinates) and `search-region <chrom> <start> <end>` (rsIDs in a chromosomal interval, with `--retmax` capped at 5000).

## Pitfalls

**ClinVar needs NCBI credentials.** Set `NCBI_EMAIL` and `NCBI_TOOL`; without them the rate limits are low and requests may be rejected. `NCBI_API_KEY` raises them further.

**gnomAD and ClinVar answer different questions.** A variant can be common and benign, or rare and pathogenic — neither database implies the other. Report frequency and clinical significance separately.

**dbSNP `--full` payloads are large.** Typically 50–500 KB, and over 1 MB for clinically significant variants. Start with the abbreviated output.

**dbSNP defaults to GRCh38.** Passing `--assembly` changes the coordinate system; be explicit when mixing with data from other sources.

**HGVS strings must match the assembly exactly.** `resolve-hgvs` tries GRCh38 and GRCh37, and returns an error naming both if the expression resolves to nothing. The accession version is part of the string — `NC_000008.11` for GRCh38, `NC_000008.10` for GRCh37 — and the position is 1-based with `g.` for genomic coordinates.

**ClinVar's `search` returns IDs, not annotations.** Run `summary` afterwards to get clinical significance.

**ClinVar assertions are not a consensus.** Multiple submissions with differing classifications are common, and the review star rating reflects how much expert review a record has had. Preserve that distinction rather than flattening to a single label.

**gnomAD consequence filters use their own vocabulary.** `pLoF`, `missense` and similar are gnomAD's terms, not VEP's.

**Not every rsID is in gnomAD.** An rsID absent from the gnomAD reference set returns `{"error": "Could not resolve rsID ..."}`. Check the returned record rather than assuming the variant has no frequency data.

## Verification

A gnomAD frequency lookup returns the variant under `data.variant`:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gnomad_database/scripts/get_variant_frequency.py \
  --rsid rs268 --output /ftmp/freq.json \
  && jq -r '.data.variant.variant_id' /ftmp/freq.json
```

A ClinVar search returns variant IDs, and `count` confirms the total before a large fetch:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/clinvar_database/scripts/clinvar_api.py \
  count --query "BRCA1[gene]" --output /ftmp/count.json \
  && jq '.total_count' /ftmp/count.json
```

A dbSNP lookup returns the rsID it resolved:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/dbsnp_database/scripts/dbsnp_cli.py \
  get-variant 268 --output /ftmp/rs268.json \
  && jq -r '.refsnp_id' /ftmp/rs268.json
```

A gnomAD gene constraint lookup returns the constraint metrics:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gnomad_database/scripts/get_gene_constraint.py \
  --gene PCSK9 --output /ftmp/constraint.json \
  && jq '.data.gene.gnomad_constraint | {pli, oe_lof}' /ftmp/constraint.json
```

## Citation

- **gnomAD** — https://gnomad.broadinstitute.org/policies and https://gnomad.broadinstitute.org/data. gnomAD data has use restrictions; check the policies page before redistribution.
- **ClinVar** — https://www.ncbi.nlm.nih.gov/clinvar/
- **dbSNP** — https://www.ncbi.nlm.nih.gov/snp/

The upstream license and terms-of-use table travels with the image at `/opt/science-skills/SKILL_LICENSES.md`.
