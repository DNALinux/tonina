---
name: genome_annotation
description: Retrieve gene models, sequences and annotations from Ensembl and NCBI E-utilities using the science-api container, for gene resolution, transcripts, variants and cross-database links
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, genome, annotation, ensembl, ncbi, e-utilities, gene-model, transcripts, sequence, api]
    category: bioinformatics
    requires_toolsets: [terminal]
    envVars:
    - name: NCBI_API_KEY
      required: false
      description: NCBI API key. Raises the E-utilities rate limit above the default 3 requests per second.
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

# Genome Annotation

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Two complementary sources for gene models and sequences:

- **Ensembl REST** — gene models, transcripts, exon structure, coordinates, sequence and variant effect prediction
- **NCBI E-utilities** — protein and nucleotide sequences, cross-database links, and searches across Entrez databases

The container `dnalinux/science-api:1.4.0` carries a client for each. Ensembl and NCBI are both public APIs, so the container needs internet access.

## When to Use

- **What is this gene's identifier and position?** — Ensembl, resolving a symbol to an ENSG
- **What transcripts does this gene have?** — Ensembl, listing the transcript set
- **What are the exons and UTRs?** — Ensembl, transcript structure
- **What does this variant do?** — Ensembl VEP
- **What is the sequence at this locus?** — Ensembl, or NCBI
- **Fetching a protein or nucleotide sequence** — NCBI, by accession
- **Following a cross-database link** — NCBI elink, from nuccore to protein
- **Finding sequences by gene name** — NCBI gene-protein

Do not use this skill for expression values or variant frequencies — the `gene_expression` and `variant_databases` skills cover those.

## Choosing a Source

| Question | Use |
|---|---|
| Gene models, transcripts, exons, coordinates | Ensembl |
| Variant effect prediction | Ensembl VEP |
| Protein and nucleotide sequences by accession | NCBI |
| Cross-database links | NCBI elink |
| Searching Entrez databases | NCBI search |

Ensembl is the better source for gene structure; NCBI is the better source for sequences and for links between databases.

## Procedure

### 1. Ensembl — resolve a gene symbol

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ensembl_database/scripts/ensembl_api.py \
  resolve-gene BRCA1 --output /ftmp/resolved.json
```

Accepts a symbol, an alias or a RefSeq ID. The record carries the ENSG, biotype, coordinates, strand, canonical transcript and assembly.

### 2. Ensembl — gene summary and transcripts

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ensembl_database/scripts/ensembl_api.py \
  gene-summary ENSG00000012048 --output /ftmp/summary.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ensembl_database/scripts/ensembl_api.py \
  transcripts ENSG00000012048 --output /ftmp/transcripts.json
```

The transcript listing nests each transcript under `Transcript`, with its exons, translation and MANE status. Narrow it with `--only-mane` or `--only-canonical`.

### 3. Ensembl — structure, protein and sequence

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ensembl_database/scripts/ensembl_api.py \
  transcript-structure ENST00000269305 --output /ftmp/structure.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ensembl_database/scripts/ensembl_api.py \
  protein-info ENST00000269305 --output /ftmp/protein.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ensembl_database/scripts/ensembl_api.py \
  protein-sequence ENST00000269305 --output /ftmp/protein.fasta

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ensembl_database/scripts/ensembl_api.py \
  get-sequence 17:7661779-7687550 --output /ftmp/sequence.txt
```

`protein-sequence` writes FASTA and `get-sequence` writes the raw sequence; both are text, not JSON.

### 4. Ensembl — variant effect and cross-references

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ensembl_database/scripts/ensembl_api.py \
  vep 17:7676154:G:A --output /ftmp/vep.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ensembl_database/scripts/ensembl_api.py \
  map-id ENSG00000141510 --external-db Uniprot_gn --output /ftmp/xrefs.json
```

VEP accepts a variant as `chr:pos:ref:alt` or an rsID.

### 5. NCBI — fetch sequences

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ncbi_sequence_fetch/scripts/ncbi_fetch.py \
  fetch-protein P04637 --output /ftmp/protein.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ncbi_sequence_fetch/scripts/ncbi_fetch.py \
  fetch-nucleotide NM_000546 --output /ftmp/nucleotide.json
```

Both return a list of records with `accession`, `header`, `sequence` and `length`.

### 6. NCBI — search and follow links

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ncbi_sequence_fetch/scripts/ncbi_fetch.py \
  search "tp53[gene] AND human[orgn]" -d protein --retmax 5 \
  --output /ftmp/search.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ncbi_sequence_fetch/scripts/ncbi_fetch.py \
  elink NM_000546 --dbfrom nuccore --db protein \
  --output /ftmp/links.json
```

Search returns `ids`, `total_count` and `returned_count`; elink returns `linked_ids` and `count`.

Other subcommands: `cds-translate`, `gene-protein` (needs `--organism`), `locus-protein`, `pubmed-proteins`, `patent-search`, `organism-length`.

## Pitfalls

**Ensembl scripts print human-readable text to stdout.** The JSON goes to the `--output` file. Reading stdout as JSON fails.

**NCBI scripts print JSON to stdout followed by a summary line**, such as `2301 total, 3 returned`. Redirect stdout directly and the trailing text makes it invalid JSON — always use `--output`.

**Ensembl's `--external-db` names are Ensembl's, not the other database's.** `UniProt` returns nothing; the working name is `Uniprot_gn`. `HGNC` and `RefSeq_mRNA` also work.

**Ensembl gene-summary needs an Ensembl ID, not a symbol.** `gene-summary BRCA1` fails with *"ID 'BRCA1' not found"* — resolve the symbol first.

**NCBI `elink` needs both `--dbfrom` and `--db`.** They name the source and target Entrez databases.

**NCBI `gene-protein` needs `--organism`**, and the results include many partial entries. The `total_count` for `TP53` is over 2,000 because it includes PCR-amplified fragments — check `length` and the header before using a record.

**Some NCBI links legitimately return nothing.** A PubMed article with no linked protein records gives `count: 0` rather than an error.

**Coordinates differ between assemblies.** Ensembl defaults to GRCh38; pass `--assembly` to change it, and keep track of which one your other data uses.

**VEP returns a list**, one entry per input variant, even for a single variant.

## Verification

An Ensembl resolution reports the gene it found:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ensembl_database/scripts/ensembl_api.py \
  resolve-gene BRCA1 --output /ftmp/resolved.json \
  && jq -r '.id' /ftmp/resolved.json
```

An NCBI search returns the total hit count:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ncbi_sequence_fetch/scripts/ncbi_fetch.py \
  search "tp53[gene] AND human[orgn]" -d protein --retmax 3 \
  --output /ftmp/search.json \
  && jq '.total_count' /ftmp/search.json
```

An NCBI sequence fetch returns the accession and length:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ncbi_sequence_fetch/scripts/ncbi_fetch.py \
  fetch-protein P04637 --output /ftmp/protein.json \
  && jq '.[0] | {accession, length}' /ftmp/protein.json
```

## Citation

- **Ensembl** — https://github.com/Ensembl/ensembl-rest/wiki and https://useast.ensembl.org/index.html
- **NCBI** — https://www.ncbi.nlm.nih.gov/ and https://www.ncbi.nlm.nih.gov/home/about/policies/

The upstream license and terms-of-use table travels with the image at `/opt/science-skills/SKILL_LICENSES.md`.
