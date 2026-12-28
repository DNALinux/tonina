---
name: protein_structure
description: Search and analyze protein structures from PDB, AlphaFold DB and Foldseek using the science-api container, for experimental structures, predicted models and structural similarity
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, structure, protein, pdb, alphafold, foldseek, cif, plddt, pae, domains, api]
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

# Protein Structure

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Three sources of three-dimensional structure:

- **PDB** — experimentally determined structures from the Protein Data Bank, with metadata and coordinate files
- **AlphaFold DB** — predicted models for almost every UniProt entry, with confidence data (pLDDT) and inter-residue distance predictions (PAE)
- **Foldseek** — structural similarity search against AlphaFold, PDB and other structure databases

The container `dnalinux/science-api:1.4.0` carries a client for each. All three call public APIs, so the container needs internet access.

## When to Use

- **What experimental structure exists for this protein?** — PDB, by UniProt accession
- **Downloading coordinates** — PDB, as mmCIF or legacy PDB format
- **What does the structure look like?** — PDB metadata, or the AlphaFold model
- **How confident is this model?** — AlphaFold pLDDT, and the PAE matrix for domain boundaries
- **Is this protein structurally similar to something known?** — Foldseek
- **What domains does this structure contain?** — the PAE domain analysis, or a structural search

## Choosing a Source

| Question | Use |
|---|---|
| Experimental structure | PDB |
| Predicted model for any protein | AlphaFold DB |
| Model confidence and domain layout | AlphaFold pLDDT and PAE |
| Structural homologues | Foldseek |

AlphaFold covers far more proteins than PDB, so check it when PDB has nothing.

## Procedure

### 1. PDB — search for structures

The search takes a JSON query object and a return type:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pdb_database/scripts/search_pdb.py \
  --query '{"query":{"type":"terminal","service":"text","parameters":{"attribute":"rcsb_polymer_entity_container_identifiers.reference_sequence_identifiers.database_accession","operator":"exact_match","value":"P04637"}},"return_type":"entry"}' \
  --return_type entry --rows 5 --output /ftmp/structures.json
```

The response carries `total_count` and a `result_set` of identifiers and scores. Return types: `entry`, `assembly`, `polymer_entity`, `non_polymer_entity`, `polymer_instance`, `mol_definition`. Add `--count-only` for just the count.

### 2. PDB — metadata via GraphQL

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pdb_database/scripts/fetch_pdb_metadata.py \
  --query '{ entry(entry_id: "4HHB") { rcsb_id struct { title } rcsb_entry_info { resolution_combined polymer_entity_count_protein } } }' \
  --output /ftmp/metadata.json
```

The result nests under `data`. The GraphQL schema is browsable at https://data.rcsb.org.

### 3. PDB — download coordinates

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pdb_database/scripts/download_coordinate_files.py \
  --format mmcif --ids 4HHB --output_dir /ftmp/structures
```

`--ids` takes a comma-separated list, and `--format` is `mmcif` or `pdb`.

### 4. AlphaFold — fetch a model

```bash
podman run --rm -e POLITE_HTTP_USER_AGENT="tonina/1.0 (https://dnalinux.com)" \
  -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/alphafold_database_fetch_and_analyze/scripts/fetch_structure.py \
  P04637 -o /ftmp/alphafold
```

Writes three files into the output directory: the model (`AF-P04637-F1-model_v6.cif`), the metadata (`AF-P04637-F1-metadata.json`) and the predicted aligned error matrix (`AF-P04637-F1-predicted_aligned_error_v6.json`).

### 5. AlphaFold — confidence and domains

pLDDT, per-residue confidence:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/alphafold_database_fetch_and_analyze/scripts/analyze_plddt.py \
  /ftmp/alphafold/AF-P04637-F1-metadata.json
```

PAE, for domain boundaries:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/alphafold_database_fetch_and_analyze/scripts/analyze_pae.py \
  /ftmp/alphafold/AF-P04637-F1-predicted_aligned_error_v6.json
```

Both print a **human-readable report to stdout**, not JSON.

### 6. Foldseek — structural similarity search

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/foldseek_structural_search/scripts/search.py \
  /ftmp/structures/pdb_00004hhb.cif --databases "afdb-swissprot" \
  --output /ftmp/foldseek.json
```

The response holds `queries`, `results`, `mode` and `type`.

## Pitfalls

**AlphaFold requires a User-Agent.** Without `POLITE_HTTP_USER_AGENT` the API returns HTTP 403 and the script silently writes nothing while still exiting 0. Always set it.

**Foldseek needs an uncompressed structure file.** The `.cif.gz` file that the PDB downloader produces fails with *"Foldseek job failed on the server"*. Decompress it first:

```bash
gunzip -k structures/pdb_00004hhb.cif.gz
```

**Foldseek database names are from a fixed list.** Passing `afdb` fails with *"Invalid database(s) provided"*; the allowed values are `afdb50`, `afdb-swissprot`, `pdb100`, `BFVD`, `mgnify_esm30`, `cath50`, `gmgcl_id`, `bfmd` and `afdb-proteome`.

**The PDB downloader renames the file.** `4HHB` becomes `pdb_00004hhb.cif.gz` — a `pdb_` prefix, a zero-padded five-digit ID, lowercased, gzipped. Do not assume the file name matches the PDB ID.

**pLDDT and PAE output is text.** To parse them, capture stdout rather than looking for a JSON file.

**AlphaFold's model version suffix is in the filename** (`-model_v6`). Scripts expect the current version; a stale filename may not match.

**PAE means predicted aligned error, in ångström.** A low PAE between two residues means their relative position is confidently determined; a high PAE means it is not. It is a measure of relative position, not of absolute accuracy.

**pLDDT buckets are the standard ones** — very low below 50, low 50–70, confident 70–90, very high above 90.

**Foldseek's TM-score is against the query structure**, so a high score means the two are structurally similar, not that they are orthologs.

## Verification

A PDB search returns a total count alongside the result set:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pdb_database/scripts/search_pdb.py \
  --query '{"query":{"type":"terminal","service":"text","parameters":{"attribute":"rcsb_polymer_entity_container_identifiers.reference_sequence_identifiers.database_accession","operator":"exact_match","value":"P04637"}},"return_type":"entry"}' \
  --return_type entry --count-only --output /ftmp/count.json \
  && jq '.total_count' /ftmp/count.json
```

An AlphaFold fetch writes the three expected files:

```bash
ls /ftmp/alphafold/AF-P04637-F1-*
```

A pLDDT analysis prints the global score:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/alphafold_database_fetch_and_analyze/scripts/analyze_plddt.py \
  /ftmp/alphafold/AF-P04637-F1-metadata.json | grep "Global pLDDT"
```

A Foldseek search returns a `results` array:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/foldseek_structural_search/scripts/search.py \
  /ftmp/structures/pdb_00004hhb.cif --databases "afdb-swissprot" \
  --output /ftmp/foldseek.json \
  && jq '.results | length' /ftmp/foldseek.json
```

## Citation

- **PDB / RCSB** — https://www.rcsb.org/pages/usage-policy
- **AlphaFold DB** — https://alphafold.ebi.ac.uk/
- **Foldseek** — https://search.foldseek.com/search and https://github.com/steineggerlab/foldseek

The upstream license and terms-of-use table travels with the image at `/opt/science-skills/SKILL_LICENSES.md`.
