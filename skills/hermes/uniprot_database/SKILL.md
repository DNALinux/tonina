---
name: uniprot_database
description: Search and retrieve protein metadata, function, taxonomy and sequences from UniProtKB, UniParc and UniRef using the science-api container
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, protein, database, uniprot, annotation, api, rest]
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

# UniProt Database Access

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Provides direct programmatic access to the UniProt Knowledgebase (UniProtKB), the non-redundant sequence archive (UniParc), and clustered sequence sets (UniRef). Use this skill for protein discovery, cross-referencing, retrieval of curated biological data, and low-level database lookups.

The container `dnalinux/science-api:1.4.0` carries the upstream `uniprot_tools.py` script and its dependencies. The script talks to the public UniProt REST API, so the container needs internet access — default container networking is fine, do **not** pass `--network=none`.

## When to Use

- **Searching for protein function** — querying functional annotations, GO terms, subcellular locations
- **Searching for protein sequence** — retrieving reviewed or unreviewed sequences by name, gene or taxonomy
- **Understanding organism relationships** — resolving UniProtKB, UniParc and UniRef identifiers to one another
- **Large-scale metadata retrieval** — fetching annotations for thousands of proteins via streaming
- **Sequence discovery** — finding orthologs or non-model proteins through UniParc
- **ID mapping** — converting identifiers between UniProt and 100+ external databases
- **Historical data (UniSave)** — retrieving previous versions of entries, or tracking deleted sequences

Do not use this skill for sequence alignment, protein folding, or sequence similarity search — those belong to the dedicated MSA and similarity-search skills.

The UniProt REST API needs no key, so there is nothing to configure before the first call. Terms of use are at https://www.uniprot.org/help/license.

## Choosing the Mode

- **`get`** — metadata and sequence for one known accession. Also reaches UniSave history via `--dataset unisave`.
- **`search`** — discovery and exploration. Use `--limit 5` to sanity-check a query before a larger fetch.
- **`stream`** — bulk retrieval of large result sets (up to 10,000,000 entries). Does **not** support `--limit`; always returns everything matched.
- **`count`** — how many entries match. Run this before any bulk `search` or `stream`.
- **`map`** — convert identifiers between UniProt and other databases.
- **`sparql`** — graph queries for counting, exact sequence matches and cross-database lookups.

Prefer `count`, then `stream` or `sparql` for bulk work. Use `search` for exploration.

## Procedure

### 1. Count before you fetch

Always check the result count before running a `search` or `stream`:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py count "taxonomy_id:9606"
```

### 2. Search for entries

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py \
  search "gene:p53 AND reviewed:true" --limit 5
```

Useful flags: `--dataset` (`uniprotkb`, `uniparc`, `unipref`), `--format` (`json`, `tsv`, `txt`, `fasta`), `--fields` (comma-separated field list).

Results print to stdout, so redirect to a file in the mounted directory to keep them:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py \
  search "gene:p53 AND reviewed:true" --limit 5 > p53.json
```

### 3. Retrieve a single entry

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py get P04637
```

For a historical or deleted entry, use UniSave:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py get P04637 --dataset unisave
```

### 4. Stream large result sets

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py \
  stream "taxonomy_id:9606 AND reviewed:true" --format tsv --fields accession,gene_names \
  > human_reviewed.tsv
```

### 5. Map identifiers

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py \
  map "P04637" --from_db UniProtKB_AC-ID --to_db Gene_Name
```

### 6. Run a SPARQL query

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py sparql \
  'PREFIX up: <http://purl.uniprot.org/core/> SELECT ?protein WHERE { ?protein a up:Protein ; up:reviewed true . } LIMIT 5'
```

To look up a protein by its exact amino acid sequence, use SPARQL — the REST `/search` endpoint does not accept sequence strings:

```text
PREFIX up: <http://purl.uniprot.org/core/>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT ?protein ?name WHERE {
  ?protein a up:Protein ;
           up:sequence/rdf:value "SEQUENCE_HERE" .
  OPTIONAL {
    ?protein up:recommendedName/up:fullName ?name .
  }
}
```

For UniParc, query the sequence graph directly:

```text
PREFIX up: <http://purl.uniprot.org/core/>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT ?uniparc ?val WHERE {
  GRAPH <http://sparql.uniprot.org/uniparc> {
    ?uniparc a up:Sequence ;
             rdf:value ?val .
    FILTER (?val = "SEQUENCE_HERE")
  }
}
```

Counting proteins per organism, for example:

```text
PREFIX up: <http://purl.uniprot.org/core/>
PREFIX taxon: <http://purl.uniprot.org/taxonomy/>
SELECT (COUNT(?protein) AS ?count) WHERE {
  ?protein a up:Protein ;
           up:reviewed true ;
           up:organism taxon:9606 .
}
```

### 7. Filter JSON output

The container ships the `jp` JSON filter:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  sh -c 'python /skills/uniprot_database/scripts/uniprot_tools.py search "insulin" --limit 5 | jp "results[].primaryAccession"'
```

## Query Syntax

- **No commas in lists** — commas are treated as literals. Use capitalized `OR`: `accession:(P12345 OR P67890)`.
- **A space means AND** — `gene:p53 human` searches for both.
- **Use field-specific filters.** A broad text search matches full metadata including publication titles, so `search "term"` returns false positives. Prefer `cc_function:` or `protein_name:` for functional discovery.

## Pitfalls

**`name:` is not a query field.** Use `protein_name:` instead.

**Accessions and UniParc IDs are not interchangeable.** UniProtKB accessions (e.g. `P04637`) carry functional metadata; UniParc IDs (`UPI...`) identify sequences only. Map between them with the `map` mode.

**Target database name for ID mapping.** Use `UniProtKB`, not `UniProtKB-AC`.

**Non-model organisms may only exist in UniParc.** When a gene search returns nothing, pivot to the protein name (`protein_name:Alpha-crystallin A`), then search the `uniparc` dataset, then resolve the human or mouse ortholog to find the correct naming.

**Do not assume what an identifier means.** Never assume you know the meaning of a keyword, GO term or Pfam ID — look it up in UniProt before using it in a search.

**`stream` ignores `--limit`.** It always returns the full result set.

**TXT and other line-oriented formats are unreliable with `--limit`** on paginated searches, because `--limit` applies to lines rather than entries. Use `--format json` for bulk work.

**Do not give up on a complex query.** If a search fails, switch to SPARQL.

**The script writes to stdout, not to a file.** Unlike most Tonina skills, the upstream script has no `--output` flag. Redirect stdout to a file in the mounted directory, and use `-w /ftmp` so relative paths land there.

## Verification

A result set that contains a `primaryAccession`, an `entryType` and an `organism` object confirms the call reached the API:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py \
  search "insulin" --limit 1 --format json | jq '.results[0] | {primaryAccession, entryType}'
```

Expected for a human insulin query:

```json
{
  "primaryAccession": "P01308",
  "entryType": "UniProtKB reviewed (Swiss-Prot)"
}
```

If the command fails with a connection error, the container had no network access. If it returns zero results, check the query syntax above before assuming the entry is absent.

## Citation

If the user asks for a citation for UniProt, provide:

The UniProt Consortium, UniProt: the Universal Protein Knowledgebase in 2023, NAR 51(D1):D523–D531, https://doi.org/10.1093/nar/gkac1072
