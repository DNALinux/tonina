---
name: via-align
description: Pairwise protein structure alignment and fast structural similarity searches across PDB/mmCIF files, folders, and databases
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, protein-structure, structural-alignment, structural-search, pdb, mmcif, superposition]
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

# via-align Protein Structure Alignment

> **Container runtime:** the commands below use `podman`. On a host without Podman, substitute `docker` and omit `--userns=keep-id`. On Linux with Docker, add `--user $(id -u):$(id -g)` when needed to keep output files owned by the current user. The other flags are identical.

via-align finds and aligns similar protein structures. It accepts PDB and mmCIF files, either plain or gzip-compressed (`.gz`), and supports pairwise alignment, folder searches, all-against-all comparisons, and reusable structure databases.

Use image `dnalinux/via-align:0.3.1-conda`. The image includes the required `mkdssp` runtime; no network access is needed for local structures.

## When to Use

**Appropriate scenarios:**
- Aligning two protein structures and measuring their geometric similarity
- Searching a query structure against a folder or database of structures
- Comparing experimental structures with predicted models
- Producing aligned sequences, residue-pair mappings, or superposed PDB files

**Not suitable for:**
- Sequence-only alignment without three-dimensional coordinates → Use MUSCLE or Clustal Omega
- Aligning whole multichain complexes; via-align compares single chains from the first model
- Structures without protein C-alpha atoms, including nucleic-acid-only files
- Treating a high structural score alone as proof of function, orthology, or common descent

## Procedure

### 1. Run the bundled pairwise example

```bash
podman run --rm dnalinux/via-align:0.3.1-conda \
  via-align \
  /usr/local/share/via-align/example/1mbo.cif \
  /usr/local/share/via-align/example/1ash.cif
```

The example reports chain `1mbo_A` against `1ash_A`, with Z-score `17.45`, 139 aligned residue pairs, RMSD `2.00` Å, and approximately 91% coverage. `score` and `score+z` are `-` because a named pairwise alignment does not perform a search.

### 2. Align local structures and save complete results

Mount the directory containing the inputs. Paths passed to `via-align` must be container paths under `/ftmp`, not unmounted host paths.

```bash
podman run --rm --userns=keep-id \
  -v $(pwd):/ftmp:Z -w /ftmp \
  dnalinux/via-align:0.3.1-conda \
  via-align /ftmp/query.cif /ftmp/target.pdb \
  --alignment --residues \
  -o /ftmp/alignment.tsv
```

`--alignment` adds the aligned query and target sequences. `--residues` adds each aligned residue pair in author numbering. The TSV file contains all result columns; the interactive screen table is shortened.

To select one chain, append `:` and the chain identifier to the input path:

```bash
podman run --rm --userns=keep-id \
  -v $(pwd):/ftmp:Z -w /ftmp \
  dnalinux/via-align:0.3.1-conda \
  via-align /ftmp/query.cif:B /ftmp/target.cif:A \
  -o /ftmp/chain_alignment.tsv
```

### 3. Search a folder of structures

The target folder and its subfolders are searched for PDB/mmCIF structures:

```bash
podman run --rm --userns=keep-id \
  -v $(pwd):/ftmp:Z -w /ftmp \
  dnalinux/via-align:0.3.1-conda \
  via-align /ftmp/query.cif /ftmp/structures/ \
  --min-z 4 --threads $(nproc) \
  -o /ftmp/hits.tsv
```

Search hits are ordered by `score+z` by default. `--min-z` filters displayed and saved rows but does not change their scores or alignments. Add `--max-hits N` to limit the number aligned per query; selection is by search score, not by final `score+z`.

For an all-against-all comparison, supply only the folder:

```bash
podman run --rm --userns=keep-id \
  -v $(pwd):/ftmp:Z -w /ftmp \
  dnalinux/via-align:0.3.1-conda \
  via-align /ftmp/structures/ --threads $(nproc) \
  -o /ftmp/all_against_all.tsv
```

### 4. Reuse a database for repeated searches

Build the database once, then search one or more query structures against it:

```bash
podman run --rm --userns=keep-id \
  -v $(pwd):/ftmp:Z -w /ftmp \
  dnalinux/via-align:0.3.1-conda \
  via-align createdb /ftmp/structures/ /ftmp/via_db

podman run --rm --userns=keep-id \
  -v $(pwd):/ftmp:Z -w /ftmp \
  dnalinux/via-align:0.3.1-conda \
  via-align search /ftmp/queries/ /ftmp/via_db /ftmp/database_hits.tsv \
  --min-z 4 --threads $(nproc)
```

The database directory contains binary data and a text `chains.tsv`; keep the directory together. Use `via-align COMMAND --help` for additional database commands such as `createindex`, `allvsall`, `lookup`, and `extract`.

### 5. Write superposed structures

```bash
podman run --rm --userns=keep-id \
  -v $(pwd):/ftmp:Z -w /ftmp \
  dnalinux/via-align:0.3.1-conda \
  via-align /ftmp/query.cif /ftmp/target.cif \
  --superpose /ftmp/superposed --matrix \
  -o /ftmp/superposition.tsv
```

Each superposition is a PDB file with the query as chain A and target as chain B. Ligands, water, and hydrogens are omitted. `--matrix` adds the rotation and shift needed to transform the original target onto the query, plus fit statistics. Superposed files are named `<query>_<query_chain>+<target>_<target_chain>.pdb`; select chains explicitly when an input contains multiple protein chains.

## Pitfalls

**Pairwise results have no search score.** For two named files, interpret `z`, `aligned`, `cover`, `rmsd`, and `identity`; do not apply the search-only `score+z` thresholds to the missing pairwise score.

**A search miss is not proof of unrelated structures.** Fast searches can miss weak or partial matches. For a created database, `via-align search QUERY DB OUTPUT --exhaustive` aligns against every chain, ranks by Z alone, and is substantially slower.

**Only single chains of the first model are compared.** Select chains explicitly when necessary. Chains shorter than 10 residues or lacking C-alpha atoms may be rejected as `no usable protein chain`.

**Coverage uses the longer chain.** `cover` is the aligned share of the longer chain. `q_range` and `t_range` use author numbering and may span internal unaligned gaps. `rmsd` is C-alpha RMSD over all aligned pairs; a viewer's rigid-core superposition RMSD can differ.

**Predicted models may need explicit handling.** Long low-pLDDT regions are excluded by default. If automatic detection fails for a predicted model whose B-factor column contains pLDDT, use `--input-kind predicted`, or `--query-kind predicted` / `--target-kind predicted` for one side. Do not disable the pLDDT filter without a specific reason.

**Bind-mount permissions matter under rootless Podman.** This image runs as user `dnalinux`. Keep `--userns=keep-id` for commands that write TSV, database, or superposition files into `/ftmp`; otherwise the container may receive `Permission denied`.

**Large searches need resource control.** Reduce `--threads` if memory is limited. For very large all-against-all runs, set `--max-hits` to avoid unbounded result memory.

## Verification

Check both via-align and its DSSP dependency:

```bash
podman run --rm dnalinux/via-align:0.3.1-conda via-align version
```

The expected via-align version is `0.3.1`, and the version output should report `mkdssp` 4.3 or later.

For saved output, confirm that the TSV has a header and at least one result:

```bash
head -n 2 alignment.tsv
```

A query with no hits may produce no result row. Exit codes are `0` for success, `1` when some inputs could not be used, and `2` for failure; inspect stderr rather than relying only on the presence of an output file.

## Key Parameters

| Option | Description |
|---|---|
| `-o FILE` | Write complete tab-separated results to a file |
| `--alignment` | Add aligned query and target sequences |
| `--residues` | Add aligned residue pairs in author numbering |
| `--superpose DIR` | Write superposed PDB files |
| `--matrix` | Add fit statistics and the target-to-query rotation and shift |
| `--min-z Z` | Retain rows at or above a Z-score; use `off` for no Z filter |
| `--min-score X` | Set the search-score threshold for alignments |
| `--max-hits N` | Limit hits aligned per query; search selection is by score |
| `--sort score\|z\|both` | Sort by score, Z, or score+Z (default `both`) |
| `--exhaustive` | Align against every database chain; slower, Z-only ranking |
| `--adjust off` | Prevent other chains from adjusting pairwise alignments |
| `--input-kind predicted` | Treat inputs as predicted models with pLDDT in the B column |
| `--threads N` | Set the number of worker threads |
| `--no-cache` | Do not write the local folder-search cache |

## Citation

Cite via-align version **0.3.1** and:

Peter H. Yoon, Jonah Kallenbach, Tianyi Peng, Raul S. Molina, Chew Chai, Anqi Chen, Alex Lorenz, Januka S. Athukoralage, Peter Yin, Jacob A. Blum, Benjamin R. Doughty, Ethan B. Richman, Eli L. Moss, Morgan L. Maeder, Jonathan Hsu, Katherine Grue, Ammar Rizvi, Eric Kauderer-Abrams, Matthew G. Durrant, Nicholas T. Perry. Scaling agentic discovery reveals anomalous biological phenomena. bioRxiv 2026.12.17.774882; doi: https://doi.org/10.64898/2026.12.17.774882

Container source and build details: https://github.com/DNALinux/OmicsContainers/tree/main/containers/via-align
