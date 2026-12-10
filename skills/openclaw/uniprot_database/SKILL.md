---
name: uniprot-database
description: "Access UniProtKB, UniParc and UniRef for protein metadata, function, taxonomy and sequences via the science-api container."
metadata:
  openclaw:
    emoji: "🧬"
    requires:
      bins: ["docker"]
    install:
      - id: apt
        kind: apt
        package: podman-docker
        bins: ["podman", "docker"]
        label: "Install Docker"
---

# UniProt Database Access

Programmatic access to UniProtKB (the curated knowledgebase), UniParc (the non-redundant sequence archive) and UniRef (clustered sequence sets). Use for protein discovery, cross-referencing, functional annotation and low-level database lookups.

Not for sequence alignment, protein folding, or similarity search — use the dedicated MSA and similarity-search skills for those.

The `dnalinux/science-api:1.0.0` container carries the upstream `uniprot_tools.py` script. It calls the public UniProt REST API, so the container needs internet access. Do not pass `--network=none`. The API needs no key.

**Before the first use**, notify the user to check https://www.uniprot.org/help/license and https://www.uniprot.org/help/api_queries, and record the notification in `.licenses/uniprot_database_LICENSE.txt` in the workspace root if that file does not already exist.

## When to use it

- Querying functional annotations, GO terms, subcellular locations
- Retrieving sequences by name, gene or taxonomy
- Resolving UniProtKB, UniParc and UniRef identifiers to one another
- Fetching annotations for thousands of proteins
- Finding orthologs or non-model proteins through UniParc
- Converting identifiers between UniProt and 100+ external databases
- Retrieving previous versions of entries, or tracking deleted sequences (UniSave)

## Modes

| Mode | Use for |
|---|---|
| `count` | How many entries match. Run this before any bulk fetch. |
| `search` | Discovery and exploration. Use `--limit 5` to check a query first. |
| `stream` | Bulk retrieval, up to 10M entries. No `--limit`; returns everything matched. |
| `get` | One known accession, or its UniSave history via `--dataset unisave`. |
| `map` | Converting identifiers between databases. |
| `sparql` | Counting, exact sequence matches, cross-database queries. |

## Usage

Count before you fetch:

```bash
docker run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.0.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py count "taxonomy_id:9606"
```

Search:

```bash
docker run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.0.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py \
  search "gene:p53 AND reviewed:true" --limit 5
```

Flags: `--dataset` (`uniprotkb`, `uniparc`, `unipref`), `--format` (`json`, `tsv`, `txt`, `fasta`), `--fields` (comma-separated list).

Retrieve one entry:

```bash
docker run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.0.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py get P04637
```

Stream a large result set:

```bash
docker run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.0.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py \
  stream "taxonomy_id:9606 AND reviewed:true" --format tsv --fields accession,gene_names \
  > human_reviewed.tsv
```

Map identifiers:

```bash
docker run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.0.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py \
  map "P04637" --from_db UniProtKB_AC-ID --to_db Gene_Name
```

SPARQL, for exact sequence matches and counting:

```bash
docker run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.0.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py sparql \
  'PREFIX up: <http://purl.uniprot.org/core/> SELECT ?protein WHERE { ?protein a up:Protein ; up:reviewed true . } LIMIT 5'
```

Filter the JSON with the `jp` filter shipped in the image:

```bash
docker run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.0.0 \
  sh -c 'python /skills/uniprot_database/scripts/uniprot_tools.py search "insulin" --limit 5 | jp "results[].primaryAccession"'
```

## Output

The script prints to stdout — it has no `--output` flag. Redirect to a file in the mounted directory to keep a result set:

```bash
docker run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.0.0 \
  python /skills/uniprot_database/scripts/uniprot_tools.py \
  search "insulin" --limit 5 > uniprot.json
```

JSON results carry `primaryAccession`, `entryType`, `entryAudit`, `organism` and `annotationScore` per entry.

## Query syntax

- **No commas in lists** — use capitalized `OR`: `accession:(P12345 OR P67890)`
- **A space means AND** — `gene:p53 human` searches for both
- **Use field-specific filters** — a broad text search matches publication titles too, so prefer `cc_function:` or `protein_name:` over a bare `search "term"`

## Common mistakes

- **`name:` is not a query field.** Use `protein_name:`.
- **Accessions and UniParc IDs differ.** `P04637` carries metadata; `UPI...` identifies a sequence only. Map between them with `map`.
- **ID mapping target is `UniProtKB`,** not `UniProtKB-AC`.
- **Non-model organisms may only exist in UniParc.** If a gene search returns nothing, search the protein name, then the `uniparc` dataset, then resolve the human or mouse ortholog.
- **Never assume what an identifier means.** Look it up in UniProt before searching on it.
- **`stream` ignores `--limit`** and returns the full result set.
- **TXT and other line-oriented formats are unreliable with `--limit`** on paginated searches, because the limit applies to lines rather than entries. Use `--format json` for bulk work.
- **If a complex search fails, use SPARQL** rather than giving up.
- **Output goes to stdout, not to a file.** Use `-w /ftmp` so relative paths land in the mounted directory.

## Citation

The UniProt Consortium, UniProt: the Universal Protein Knowledgebase in 2023, NAR 51(D1):D523–D531, https://doi.org/10.1093/nar/gkac1072
