---
name: regulatory_elements
description: Query transcription factor binding sites and regulatory elements from JASPAR, UCSC, UniBind and ENCODE SCREEN using the science-api container
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, regulatory, transcription-factor, binding-sites, motifs, jaspar, ucsc, unibind, encode, ccre, conservation, api]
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

# Regulatory Elements

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Four sources for transcription factor binding and regulatory annotation:

- **JASPAR** — curated transcription factor position weight matrices and their motifs
- **UCSC** — genome-browser tracks: phylogenetic conservation and per-biosample binding site signal
- **UniBind** — experimentally derived binding sites, from ChIP-seq and related assays
- **ENCODE SCREEN** — candidate cis-regulatory elements (cCREs) and their signals

The container `dnalinux/science-api:1.4.0` carries a client for each. All four call public APIs, so the container needs internet access.

## When to Use

- **What does this transcription factor bind?** — JASPAR for the position weight matrix, UniBind for experimentally observed sites
- **Which TF binds here?** — UCSC for binding signal at a locus, ENCODE for the cCRE catalog
- **Is this region conserved?** — UCSC phyloP and phastCons scores
- **What regulatory elements cover this gene?** — ENCODE SCREEN, with the nearby genes
- **Finding a motif in a sequence** — JASPAR `infer_from_sequence`

Do not use this skill for gene expression values — the `gene_expression` skill covers that.

## Choosing a Source

| Question | Use |
|---|---|
| The TF's binding motif | JASPAR |
| Sites bound in a specific assay | UniBind |
| Conservation and binding signal at a locus | UCSC |
| Catalogued regulatory elements and their signals | ENCODE SCREEN |

## Procedure

### 1. JASPAR — find a transcription factor

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/jaspar_database/scripts/jaspar_api.py \
  resolve_tf_id --name "TP53" --tax-id 9606
```

This prints the matching matrix IDs (for example `MA0106.1` for TP53). Fetch the position weight matrix with:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/jaspar_database/scripts/jaspar_api.py \
  get_tf_pwm --matrix-id MA0106.3
```

`--pseudocount` adjusts the PWM computation (default 0.8). Other subcommands: `get_tf_motif`, `get_tf_metadata`, `infer_from_sequence`, `get_tffm`.

### 2. UCSC — list tracks

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ucsc_conservation_and_tfbs/scripts/list_tracks.py \
  --search "CTCF" --output /ftmp/tracks.json
```

Returns a `tracks` array with each track's `track` name, `shortLabel`, `longLabel` and `type`.

### 3. UCSC — conservation at a region

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ucsc_conservation_and_tfbs/scripts/get_conservation.py \
  --coordinates "chr17:7661779-7677434" --output /ftmp/conservation.json
```

Fetches both phyloP100way (site-level) and phastCons100way (window-level) scores. Narrow the collection with `--collection {vertebrate,mammal,primate,vertebrate46}`, or list conserved elements with `--conserved-elements`.

### 4. UCSC — binding site signal at a region

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ucsc_conservation_and_tfbs/scripts/get_tfbs.py \
  --coordinates "chr17:7661779-7677434" --tracks "ENCFF704JSE" \
  --output /ftmp/tfbs.json
```

`--tracks` takes full UCSC track names, and accepts several at once.

### 5. UniBind — browse and download binding sites

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/unibind_database/scripts/unibind_api.py \
  list_datasets --output /ftmp/datasets.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/unibind_database/scripts/unibind_api.py \
  list_tfs --output /ftmp/tfs.json
```

Each dataset record carries a `dataset_id`, the `tf_name` and the total number of peaks. Download a dataset's sites as BED or FASTA:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/unibind_database/scripts/unibind_api.py \
  download_tfbs EXP059548.KC167_developmental_stage_6-12h_embryo.ABD-A \
  --output-dir /ftmp/unibind --format bed
```

Other subcommands: `list_species`, `list_collections`, `list_cell_lines`, `list_specific_datasets`, `get_dataset`.

### 6. ENCODE SCREEN — regulatory elements

By coordinates:

```bash
podman run --rm -e POLITE_HTTP_USER_AGENT="tonina/1.0 (https://dnalinux.com)" \
  -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/encode_ccres_database/scripts/screen_api.py \
  search --chromosome chr11 --start 5205263 --end 5207263 \
  --output /ftmp/ccres.json
```

Details for a known cCRE, and the genes linked to it:

```bash
podman run --rm -e POLITE_HTTP_USER_AGENT="tonina/1.0 (https://dnalinux.com)" \
  -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/encode_ccres_database/scripts/screen_api.py \
  details EH38E2941922 --output /ftmp/details.json

podman run --rm -e POLITE_HTTP_USER_AGENT="tonina/1.0 (https://dnalinux.com)" \
  -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/encode_ccres_database/scripts/screen_api.py \
  linked-genes EH38E2941922 --output /ftmp/linked.json
```

And the biosamples with cCRE annotations:

```bash
podman run --rm -e POLITE_HTTP_USER_AGENT="tonina/1.0 (https://dnalinux.com)" \
  -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/encode_ccres_database/scripts/screen_api.py \
  biosamples --output /ftmp/biosamples.json
```

The ENCODE portal itself is a separate query interface:

```bash
podman run --rm -e POLITE_HTTP_USER_AGENT="tonina/1.0 (https://dnalinux.com)" \
  -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/encode_ccres_database/scripts/encode_portal_api.py \
  search "type=Experiment&target.label=ZNF549" --output /ftmp/experiments.json
```

## Pitfalls

**ENCODE needs a User-Agent.** Both the portal and SCREEN return `403 Forbidden` without one. Set `POLITE_HTTP_USER_AGENT` to something identifying your tool and contact, for example `tonina/1.0 (https://dnalinux.com)`.

**UCSC track names are not labels.** `get_tfbs --tracks` needs the full track name — `ENCFF704JSE`, not `CTCF`. `CTCF_view` is a container track and fails with *"container track does not contain data, use the children of this container"*. Use `list_tracks.py` and read the `track` field.

**SCREEN's coordinate search currently returns nothing.** The `cCRESCREENSearch` query accepts the coordinates and returns no error, but an empty result set — including for the upstream project's own documented example. This is an upstream service-side issue, not an argument problem. Accession-based lookups (`details`, `linked-genes`, `biosamples`) do work, so prefer those, and treat an empty search result as "not currently returning data" rather than "no elements there".

**`orthologs` on SCREEN fails with a GraphQL type error.** The upstream client sends a `String!` where the schema expects a list. Use ENCODE's own ortholog mapping or the portal instead.

**UniBind dataset IDs are long and specific.** They combine the experiment accession, the biosample and the TF, for example `EXP059548.KC167_developmental_stage_6-12h_embryo.ABD-A`. Read them from `list_datasets` rather than composing them.

**UCSC coordinates are 1-based in the input.** The API request converts to 0-based internally, but the region you pass should use the normal genomic convention.

**Conservation and binding signal are different things.** phyloP measures sequence constraint across species; a UCSC binding track measures signal in one biosample. Neither establishes regulatory function on its own.

**JASPAR matrix IDs are versioned.** `MA0106.1`, `MA0106.2` and `MA0106.3` are different releases of the same TF. Pick the latest explicitly.

## Verification

A JASPAR resolution prints the matrix IDs it found:

```bash
podman run --rm dnalinux/science-api:1.4.0 \
  python /skills/jaspar_database/scripts/jaspar_api.py \
  resolve_tf_id --name "TP53" --tax-id 9606
```

A UCSC track listing reports how many tracks matched:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/ucsc_conservation_and_tfbs/scripts/list_tracks.py \
  --search "CTCF" --output /ftmp/tracks.json \
  && jq '.matchCount' /ftmp/tracks.json
```

A UniBind dataset listing carries the total count:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/unibind_database/scripts/unibind_api.py \
  list_datasets --output /ftmp/datasets.json \
  && jq '.count' /ftmp/datasets.json
```

A SCREEN detail lookup returns the cCRE record under `data`:

```bash
podman run --rm -e POLITE_HTTP_USER_AGENT="tonina/1.0 (https://dnalinux.com)" \
  -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/encode_ccres_database/scripts/screen_api.py \
  details EH38E2941922 --output /ftmp/details.json \
  && jq '.data | keys' /ftmp/details.json
```

## Citation

- **JASPAR** — https://jaspar.elixir.no/ and https://jaspar.elixir.no/api/
- **UCSC** — https://genome.ucsc.edu/goldenPath/help/api.html and https://genome.ucsc.edu/conditions.html
- **UniBind** — https://unibind.uio.no/
- **ENCODE** — https://www.encodeproject.org/help/rest-api/ and https://screen-v2.wenglab.org/

The upstream license and terms-of-use table travels with the image at `/opt/science-skills/SKILL_LICENSES.md`.
