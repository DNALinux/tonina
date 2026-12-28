---
name: chemical_database
description: Query small molecules and bioactive compounds from PubChem and ChEMBL using the science-api container, for identifiers, properties, safety data, bioactivity and drug mechanisms
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, chemistry, pubchem, chembl, compounds, drugs, bioactivity, safety, api]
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

# Chemical Database

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Two complementary small-molecule resources:

- **PubChem** — the NIH compound repository: identifiers, computed properties, synonyms, safety data, pharmacology and structure search
- **ChEMBL** — curated bioactive molecules: measured activity against targets, assay data, drug mechanisms, indications and warnings

The container `dnalinux/science-api:1.4.0` carries a client for each. Both call public APIs, so the container needs internet access.

## When to Use

- **What is this compound?** — PubChem, for identifiers, formula, structure and synonyms
- **What is its safety profile?** — PubChem, for GHS hazard data
- **What does this drug do?** — PubChem pharmacology, or ChEMBL mechanism
- **What can I do against this target?** — ChEMBL, for measured bioactivity
- **Which compounds are approved for this disease?** — ChEMBL, for drug indications
- **What are the known warnings?** — ChEMBL, for drug warnings
- **Finding a compound from a structure** — PubChem substructure and similarity search

Do not use this skill for protein sequences or structures — the `uniprot_database` and `protein_structure` skills cover those.

## Choosing a Source

| Question | Use |
|---|---|
| Identifier, formula, SMILES, synonyms, GHS safety | PubChem |
| Bioactivity, IC50/Ki against a target, drug mechanism | ChEMBL |

PubChem answers "what is this molecule"; ChEMBL answers "what does this molecule do to a target".

## Procedure

### 1. PubChem — resolve a name to an identifier

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pubchem_database/scripts/pubchem_api.py \
  resolve --name "aspirin" --output /ftmp/resolved.json
```

Or from an InChI:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pubchem_database/scripts/pubchem_api.py \
  resolve --inchi "InChI=1S/C9H8O4/c1-6(10)13-8-5-3-2-4-7(8)9(11)12/h2-5H,1H3,(H,11,12)" \
  --output /ftmp/resolved.json
```

The response nests the CID under `identifiers.IdentifierList.CID` and initial properties under `properties.PropertyTable`.

### 2. PubChem — properties, synonyms, safety, pharmacology

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pubchem_database/scripts/pubchem_api.py \
  properties --cid 2244 --output /ftmp/props.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pubchem_database/scripts/pubchem_api.py \
  safety --cid 2244 --output /ftmp/safety.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pubchem_database/scripts/pubchem_api.py \
  synonyms --cid 2244 --output /ftmp/synonyms.json
```

Other subcommands: `pharmacology`, `view`, `xrefs` (cross-references to other databases), `query`, `image`, `similarity`, `substructure`, `assays`, `range`.

### 3. ChEMBL — search compounds and targets

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/chembl_database/scripts/chembl_api.py \
  molecule --search "aspirin" --limit 10 --output /ftmp/molecules.json
```

Targets work the same way:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/chembl_database/scripts/chembl_api.py \
  target --search "EGFR" --limit 10 --output /ftmp/targets.json
```

### 4. ChEMBL — bioactivity

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/chembl_database/scripts/chembl_api.py \
  activity --search "aspirin" --limit 20 --output /ftmp/activities.json
```

### 5. ChEMBL — fetch by identifier, and filter

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/chembl_database/scripts/chembl_api.py \
  molecule --id CHEMBL25 --output /ftmp/aspirin.json
```

Batch fetch uses semicolon-separated IDs with `--ids`. Where free-text search is not offered, filter with `--filter KEY=VALUE` pairs.

## Pitfalls

**ChEMBL output carries a mandatory license notice.** Every response includes `_license_notice`, which states: *"Data from the ChEMBL Database. You MUST notify the user that this data comes from ChEMBL and advise them to review the ChEMBL licensing terms."* Notify the user of this whenever you report ChEMBL-derived data. The terms are at https://www.ebi.ac.uk/chembl/.

**Not every ChEMBL endpoint supports `--search`.** Using it on an unsupported endpoint returns an error with a `suggestion` field listing the searchable ones: `activity`, `assay`, `chembl_id_lookup`, `document`, `molecule`, `protein_classification`, `target`. Use `--filter KEY=VALUE` for the rest — `drug`, `mechanism`, `drug_indication`, `drug_warning` and so on.

**ChEMBL's default limit is 5.** Pass `--limit` explicitly for anything larger, and `--offset` to paginate.

**PubChem resolves names to CIDs; other subcommands need the CID.** The workflow is `resolve` first, then `properties`/`safety`/and the rest with `--cid`.

**PubChem compound records are large.** A full `view` or `assays` record can run to megabytes. Prefer `properties` and `synonyms` for routine lookups.

**ChEMBL and PubChem identifiers are different.** A ChEMBL ID (`CHEMBL25`) and a PubChem CID (`2244`) are not interchangeable — aspirin is one of the few that maps cleanly. Resolve in whichever database the question is about.

**Distinguish an assay hit from a therapeutic effect.** ChEMBL activity records are measured in vitro or in vivo assays, not clinical outcomes.

## Verification

A PubChem resolve returns the CID:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pubchem_database/scripts/pubchem_api.py \
  resolve --name "aspirin" --output /ftmp/resolved.json \
  && jq '.identifiers.IdentifierList.CID[0]' /ftmp/resolved.json
```

A ChEMBL search returns the results under `molecules`, `targets` or `activities`, alongside the license notice:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/chembl_database/scripts/chembl_api.py \
  molecule --search "aspirin" --limit 3 --output /ftmp/molecules.json \
  && jq '.molecules | length' /ftmp/molecules.json
```

Confirm the license notice is present:

```bash
jq -r '._license_notice' /ftmp/molecules.json
```

## Citation

- **PubChem** — https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest and https://pubchem.ncbi.nlm.nih.gov/docs/citation-guidelines
- **ChEMBL** — https://chembl.gitbook.io/chembl-interface-documentation/about

The upstream license and terms-of-use table travels with the image at `/opt/science-skills/SKILL_LICENSES.md`.
