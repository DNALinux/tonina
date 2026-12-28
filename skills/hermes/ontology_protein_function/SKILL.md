---
name: ontology_protein_function
description: Query Gene Ontology annotations, protein domains and families, and ontology terms from QuickGO, InterPro and EMBL-EBI OLS using the science-api container
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, ontology, gene-ontology, go, quickgo, interpro, protein-domains, families, annotations, api]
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

# Ontology and Protein Function

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Three resources for functional annotation:

- **QuickGO** — the Gene Ontology itself: term search, term relationships, and the annotations linking gene products to GO terms with evidence codes
- **InterPro** — protein families and domains: Pfam, SMART, PROSITE, PANTHER, CDD and the rest, matched against a sequence or accession
- **EMBL-EBI OLS** — the cross-ontology browser: look up terms in GO and in other ontologies such as EFO, DOID, Uberon and ChEBI, and navigate their hierarchies

The container `dnalinux/science-api:1.4.0` carries a client for each. All three call public APIs, so the container needs internet access.

## When to Use

- **What is this GO term?** — OLS for the definition, synonyms and hierarchy; QuickGO for annotations
- **What terms are annotated to this gene?** — QuickGO annotation search
- **What are the ancestors of this term?** — QuickGO `go terms --relation ancestors`
- **What domains does this protein contain?** — InterPro, by UniProt accession
- **What family does this protein belong to?** — InterPro, by Pfam or other member database
- **Looking up a term in another ontology** — OLS, for disease, anatomy or chemical ontologies
- **Finding terms by name** — OLS `search_ols`, or QuickGO `go search`

## Choosing a Source

| Question | Use |
|---|---|
| GO term details and hierarchy | OLS (definition, synonyms, parents) or QuickGO (relationships) |
| Which GO terms annotate this gene? | QuickGO annotation search |
| Protein domains and families | InterPro |
| Terms in non-GO ontologies | OLS |

InterPro also returns GO terms for a protein, so it can answer both questions at once — but QuickGO's annotation records carry the evidence code and the assigning source, which InterPro does not.

## Procedure

### 1. QuickGO — search GO terms

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/quickgo_database/scripts/quickgo_tool.py \
  go search --query "apoptosis" --limit 10 --output /ftmp/terms.json
```

Returns `results` alongside `numberOfHits` and `pageInfo`.

### 2. QuickGO — term relationships

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/quickgo_database/scripts/quickgo_tool.py \
  go terms --ids GO:0005634 --relation ancestors --output /ftmp/ancestors.json
```

`--relation` accepts `ancestors`, `descendants`, `children`, `complete` and `paths`. Multiple GO IDs go in as a comma-separated list.

### 3. QuickGO — annotations

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/quickgo_database/scripts/quickgo_tool.py \
  annotation search --geneProductId "UniProtKB:P04637" \
  --aspect biological_process --limit 20 --output /ftmp/annotations.json
```

Filter by `--goId`, `--taxonId`, `--evidenceCode`, `--qualifier`, `--aspect` (`biological_process`, `molecular_function`, `cellular_component`), `--geneProductType` and `--geneProductSubset`.

### 4. InterPro — protein domains and families

By UniProt accession, with the source database:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/interpro_database/scripts/interpro_client.py \
  fetch protein --source_db reviewed --limit 3 \
  --query_params tax_id=9606 --output /ftmp/proteins.jsonl
```

For a specific accession, `--source_db` and `--accession` must be given together:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/interpro_database/scripts/interpro_client.py \
  fetch entry --source_db pfam --accession PF00008 --limit 10 \
  --output /ftmp/pfam.jsonl
```

**The `--source_db` value depends on the endpoint.** Each accepts only specific values, and an invalid one returns a 404:

| Endpoint | Valid `--source_db` |
|---|---|
| `entry` | `interpro`, `pfam`, `cathgene3d`, `ssf`, `panther`, `cdd`, `profile`, `smart`, `ncbifam`, `prosite`, `prints`, `hamap`, `pirsf`, `sfld`, `antifam` |
| `protein` | `uniprot`, `reviewed`, `unreviewed` |
| `structure` | `pdb` |
| `taxonomy` | `uniprot` |
| `proteome` | `uniprot` |
| `set` | `pfam`, `cdd` |

`count` gives the number of matches without downloading them.

### 5. OLS — search terms

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/embl_ebi_ols/scripts/search_ols.py \
  --query "cell" --rows 10 --output /ftmp/ols.json
```

Returns `terms`, `total_found`, `results_count`, `pagination` and `status`.

### 6. OLS — term details and hierarchy

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/embl_ebi_ols/scripts/get_term.py \
  --obo_id GO:0005634 --output /ftmp/term.json
```

Returns the term under `term`. Add `--relations` for the hierarchy, or `--iri` instead of `--obo_id` for a term identified by its full IRI.

### 7. OLS — browse ontologies

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/embl_ebi_ols/scripts/get_ontology.py \
  --id go --output /ftmp/ontologies.json
```

Omit `--id` to list all available ontologies. Other scripts: `get_individual.py` (term instances), `get_property.py`, `get_stats.py`, `suggest_ols.py` (autocomplete).

## Pitfalls

**InterPro's `--source_db` is endpoint-specific and not guessed.** Passing `uniprot` to the `entry` endpoint returns *"the level 'uniprot' is not a valid Entry level"*; passing `pfam` to `protein` fails the same way. Check the table above.

**InterPro requires `--source_db` alongside `--accession`.** An accession alone returns *"a 'source_db' is required when specifying an 'accession'"*.

**InterPro output is JSON Lines, not a JSON array.** Each line is one record, so `jq` reads it with `jq -s` or you parse it line by line.

**InterPro `protein` and `entry` are different things.** `protein` retrieves UniProt entries; `entry` retrieves InterPro member database entries. To get the domains of a protein you query `entry` and filter by the linked protein.

**GO identifiers and ontologies are different.** A GO term ID like `GO:0005634` belongs to the `go` ontology. Passing it to OLS needs the ontology to be known or derivable — `--obo_id` derives it, `--iri` requires `--ontology` alongside it.

**Evidence codes matter for annotations.** A GO term assigned by IEA (Inferred from Electronic Annotation) is a computational inference, not experimental evidence. Report the code alongside the term.

**QuickGO's `--limit` caps a page, not the result set.** The `numberOfHits` field gives the true total; paginate with `--page`.

**OLS `--rows` is the page size**, while `total_found` is the total across all pages.

**InterPro annotations are InterPro's own match set**, not GO annotations. A protein's InterPro entry may carry GO terms via InterPro2GO, which is a different assignment mechanism from QuickGO's direct annotations.

## Verification

A QuickGO search reports the total hit count:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/quickgo_database/scripts/quickgo_tool.py \
  go search --query "apoptosis" --limit 3 --output /ftmp/terms.json \
  && jq '.numberOfHits' /ftmp/terms.json
```

An InterPro fetch returns one JSON object per line:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/interpro_database/scripts/interpro_client.py \
  fetch protein --source_db reviewed --limit 3 \
  --query_params tax_id=9606 --output /ftmp/proteins.jsonl \
  && jq -s 'length' /ftmp/proteins.jsonl
```

An OLS term lookup returns the term under `term`:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/embl_ebi_ols/scripts/get_term.py \
  --obo_id GO:0005634 --output /ftmp/term.json \
  && jq -r '.term.label' /ftmp/term.json
```

## Citation

- **QuickGO / Gene Ontology** — https://www.ebi.ac.uk/QuickGO and https://www.ebi.ac.uk/about/terms-of-use/
- **InterPro** — https://www.ebi.ac.uk/interpro/ and https://www.ebi.ac.uk/about/terms-of-use/
- **EMBL-EBI OLS** — https://www.ebi.ac.uk/ols4/api-docs

The upstream license and terms-of-use table travels with the image at `/opt/science-skills/SKILL_LICENSES.md`.
