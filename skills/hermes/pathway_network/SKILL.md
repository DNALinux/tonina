---
name: pathway_network
description: Query curated pathways from Reactome and protein interaction networks from STRING using the science-api container, for pathway membership, interactions and functional enrichment
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, pathways, reactome, string, interactions, ppi, enrichment, network, api]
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

# Pathway and Network

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Two resources, with different output formats:

- **Reactome** — curated biochemical pathways: which pathways a gene participates in, what happens in each, and which reactions and entities are involved
- **STRING** — protein interaction networks and functional enrichment across many organisms

The container `dnalinux/science-api:1.4.0` carries a client for each. Both call public APIs, so the container needs internet access.

## When to Use

- **What pathways is this gene in?** — Reactome
- **What happens in that pathway?** — Reactome, for the reactions and participants
- **What does this protein interact with?** — STRING, for the interaction network
- **What functions do these proteins share?** — STRING enrichment
- **Is this set of proteins more connected than chance?** — STRING PPI enrichment
- **Cross-referencing identifiers** — Reactome mapping, STRING map

Do not use this skill for expression values or variant data.

## Choosing a Source

| Question | Use |
|---|---|
| Curated pathway membership and reactions | Reactome |
| Physical and functional interactions | STRING |
| Functional enrichment over a gene set | STRING |
| Pathway or reaction lookup by name | Reactome search |

Reactome is small, expert-curated and biologically specific. STRING is large, computational and species-wide.

## Procedure

### 1. Reactome — pathways for an identifier

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/reactome_database/scripts/reactome_analysis.py \
  identifier --id TP53 --output /ftmp/pathways.json
```

The response holds `pathways` (with `stId`, `name`, `entities`, `reactions`, `species` and `inDisease`), plus `summary`, `pathwaysFound`, `identifiersNotFound`, `speciesSummary` and `resourceSummary`.

Several identifiers at once, with interactors:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/reactome_database/scripts/reactome_analysis.py \
  analyze --data TP53,BRCA1 --interactors --output /ftmp/analysis.json
```

### 2. Reactome — mapping and search

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/reactome_database/scripts/reactome_analysis.py \
  mapping --data TP53 --output /ftmp/mapping.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/reactome_database/scripts/reactome_analysis.py \
  search --query apoptosis --rows 10 --output /ftmp/search.json
```

Also `db-name` and `db-version` for the database release, and `report` for a PDF summary (which needs a token from a previous analysis).

### 3. STRING — map identifiers

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/string_database/scripts/string_cli.py \
  map --identifiers TP53 --species 9606 --output /ftmp/map.tsv
```

### 4. STRING — interaction network

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/string_database/scripts/string_cli.py \
  network --identifiers TP53 BRCA1 --species 9606 --required_score 400 \
  --output /ftmp/network.tsv
```

`--network_type {functional,physical}` selects the network type and `--add_nodes` expands it.

### 5. STRING — functional enrichment

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/string_database/scripts/string_cli.py \
  enrichment --identifiers TP53 BRCA1 MDH2 --species 9606 \
  --output /ftmp/enrichment.tsv
```

Returns categories (TISSUES, GO, DISEASES, pathways, keywords) with terms, p-values and FDR.

### 6. STRING — PPI enrichment

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/string_database/scripts/string_cli.py \
  ppi-enrichment --identifiers TP53 BRCA1 MDH2 --species 9606 \
  --output /ftmp/ppi.tsv
```

Gives the observed edge count against the expected number under a random model, with a p-value.

Other subcommands: `partners`, `homology`, `homology-best`, `functional-annotation`, `functional-terms`, `image`, `version`.

## Pitfalls

**STRING output is TSV, not JSON.** Every STRING subcommand writes tab-separated values, even when the file is named `.json`. Parse with `awk -F'\t'` or `cut`, not `jq`.

**STRING's `--api_version` is a global flag** and must come before the subcommand.

**STRING's `--species` is the NCBI taxon ID**, not a name — 9606 for human, 10090 for mouse.

**STRING identifiers are a list.** `--identifiers` takes one or more values; for `functional-terms` use `--term_text` instead.

**Reactome output can be very large.** A single identifier like TP53 maps to many pathways. Extract with `jq` rather than reading the file whole.

**Reactome `--limit` is an alias for `--page-size`** and `--offset` for `--page`. The help text shows odd metavars because of this aliasing.

**Reactome analysis is a two-step flow.** `analyze` returns a token; `report` needs that token to produce the PDF, and the report takes minutes server-side.

**Reactome's `identifier` accepts many ID types** — gene symbols, UniProt accessions, Ensembl IDs, Reactome stable IDs. Unrecognised ones appear in `identifiersNotFound` rather than causing a failure.

**STRING's combined score is a required-score filter, not a probability.** `--required_score 400` on the 0–1000 scale means "keep edges scoring at least 400".

**Enrichment p-values need correction.** STRING reports both `p_value` and `fdr`; use the FDR when comparing across categories.

## Verification

A Reactome identifier lookup reports how many pathways were found:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/reactome_database/scripts/reactome_analysis.py \
  identifier --id TP53 --output /ftmp/pathways.json \
  && jq '.pathwaysFound' /ftmp/pathways.json
```

A STRING network is tab-separated, so check the column count and the row count:

```bash
awk -F'\t' 'NR==1 {print "columns:", NF} END {print "rows:", NR-1}' /ftmp/network.tsv
```

A STRING PPI enrichment returns a single row with a p-value:

```bash
awk -F'\t' 'NR==2 {print "p_value:", $6}' /ftmp/ppi.tsv
```

## Citation

- **Reactome** — https://reactome.org/cite and https://reactome.org/license
- **STRING** — https://string-db.org/cgi/access

The upstream license and terms-of-use table travels with the image at `/opt/science-skills/SKILL_LICENSES.md`.
