---
name: gene_expression
description: Query tissue expression from GTEx and the Human Protein Atlas using the science-api container, for expression levels, eQTLs, subcellular location and tissue rankings
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, expression, gtex, hpa, transcriptomics, proteomics, eqtl, tissues, api]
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

# Gene Expression

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Two tissue-expression resources:

- **GTEx** — RNA expression across 54 human tissues, measured in TPM, with the eQTLs linking each gene's regulation to specific variants
- **Human Protein Atlas (HPA)** — protein-level expression by tissue and subcellular location, from immunohistochemistry and immunofluorescence

Both need a gene identifier, and both provide a resolution step for it.

## When to Use

- **Where is this gene expressed?** — GTEx for tissue-level RNA, HPA for protein level
- **In which tissue is it most abundant?** — GTEx top-expressed tissues, or HPA tissue expression
- **Where in the cell is the protein?** — HPA subcellular location
- **Which variants regulate this gene?** — GTEx eQTLs, for the gene or for a region
- **What is the full HPA record?** — HPA atlas entry, with consensus, prognosis and pathology annotations

Do not use this skill for expression under a specific condition or in a cell line — GTEx and HPA are both bulk tissue resources.

## Choosing a Source

| Question | Use |
|---|---|
| RNA expression across normal tissues (TPM) | GTEx |
| Protein abundance and localisation | HPA |
| Regulatory variants for a gene | GTEx eQTLs |
| Prognosis, mutation and pathology annotations | HPA atlas entry |

GTEx needs a **versioned GENCODE ID** (`ENSG00000141510.18`); HPA needs a plain **Ensembl gene ID** (`ENSG00000141510`). Each tool has its own resolver.

## Procedure

### 1. Resolve the gene identifier

GTEx:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gtex_database/scripts/gtex_cli.py \
  resolve-gencode-id TP53 --output /ftmp/gencode.json
```

Returns the versioned GENCODE ID along with the coordinates and gene type.

HPA:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/human_protein_atlas_database/scripts/hpa_cli.py \
  resolve-ensembl-id TP53 --output /ftmp/ensembl.json
```

Returns the Ensembl ID with synonyms and a description.

### 2. GTEx — expression level in tissues

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gtex_database/scripts/gtex_cli.py \
  get-median-expression ENSG00000141510.18 --output /ftmp/median.json
```

Returns one record per tissue with the median TPM. Restrict to specific tissues with `--tissues`, comma-separated.

### 3. GTEx — most expressed tissues

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gtex_database/scripts/gtex_cli.py \
  get-top-expressed-tissues ENSG00000141510.18 --n 5 --output /ftmp/top.json
```

Each record carries the tissue, its median TPM, the GTEx dataset version and the gene symbol.

### 4. GTEx — eQTLs

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gtex_database/scripts/gtex_cli.py \
  get-gene-eqtls ENSG00000141510.18 --output /ftmp/eqtls.json
```

For a region rather than a gene, use `get-eqtls-in-region` with a chromosome, start and end.

### 5. HPA — tissue expression

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/human_protein_atlas_database/scripts/hpa_cli.py \
  get-tissue-expression ENSG00000141510 --output /ftmp/hpa_tissues.json
```

Returns one record per tissue. Narrow with `--tissues`, comma-separated tissue names.

### 6. HPA — subcellular location and full entry

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/human_protein_atlas_database/scripts/hpa_cli.py \
  get-subcellular-location ENSG00000141510 --output /ftmp/subcellular.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/human_protein_atlas_database/scripts/hpa_cli.py \
  get-atlas-entry ENSG00000141510 --output /ftmp/entry.json
```

`search-hpa` finds entries by attribute instead of by gene.

## Pitfalls

**The two tools use different identifier formats.** GTEx wants the versioned GENCODE ID with its `.18` suffix; HPA wants the bare Ensembl gene ID. Passing the wrong one fails — resolve with the matching resolver rather than editing the string by hand.

**GTEx median TPM is not a fold change.** It is an absolute expression level per tissue. Comparing tissues is meaningful; comparing different genes is not, because TPM is not comparable across genes with different lengths.

**HPA reports protein, GTEx reports RNA.** They often agree on which tissues express a gene, but not always — post-transcriptional regulation is the usual reason they diverge. Both are bulk tissue data, not cell-type resolution.

**eQTLs are statistical associations.** They are not proof of causal regulation, and they are specific to the tissues and samples GTEx sampled.

**The `--tissues` argument is a comma-separated list** in both tools, and the identifiers differ — GTEx uses tissue site IDs such as `Cells_EBV-transformed_lymphocytes`, while HPA uses tissue names.

**GTEx dataset versions matter.** Records carry a `datasetId` such as `gtex_v10`; quote it when comparing across runs.

**HPA's atlas entry is a large composite.** It includes many annotation sections, so parse the parts you need rather than dumping the whole record.

## Verification

A GTEx expression query returns one record per tissue, each with a `median` value in TPM:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gtex_database/scripts/gtex_cli.py \
  get-median-expression ENSG00000141510.18 --output /ftmp/median.json \
  && jq 'length' /ftmp/median.json
```

A GTEx top-tissues query returns records carrying `tissueSiteDetailId` and `median`:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/gtex_database/scripts/gtex_cli.py \
  get-top-expressed-tissues ENSG00000141510.18 --n 5 --output /ftmp/top.json \
  && jq '.[0] | {tissueSiteDetailId, median, unit}' /ftmp/top.json
```

An HPA tissue expression query returns one record per tissue:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/human_protein_atlas_database/scripts/hpa_cli.py \
  get-tissue-expression ENSG00000141510 --output /ftmp/hpa_tissues.json \
  && jq 'length' /ftmp/hpa_tissues.json
```

## Citation

- **GTEx** — https://gtexportal.org/home/documentationPage and https://gtexportal.org/home/license. GTEx data has use restrictions; review the license before redistribution.
- **Human Protein Atlas** — https://www.proteinatlas.org/about/licence

The upstream license and terms-of-use table travels with the image at `/opt/science-skills/SKILL_LICENSES.md`.
