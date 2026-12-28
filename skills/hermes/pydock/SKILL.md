---
name: pydock
description: Molecular docking and virtual screening with pyDOCK (UCSF DOCK 3.8 in Python) - receptor grid preparation, ligand building from SMILES, ZINC22 streaming, pose scoring, and docking
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, docking, molecular-docking, virtual-screening, ucsf-dock, structural-biology, protein-ligand, zinc22, smiles]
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

# pyDOCK - UCSF DOCK 3.8 in Python

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), substitute `docker` in place of `podman` and omit `--userns=keep-id`. On Linux with Docker, add `--user $(id -u):$(id -g)` when needed to keep output files owned by the current user. All other flags are identical.

pyDOCK (`ucsf-dock` 0.9.0) is an all-in-one Python port of **UCSF DOCK 3.8**. It bundles the original Fortran DOCK 3.8 executable alongside a Python/Numba docking engine, receptor grid preparation (`blastermaster`, `DockOpt`), ligand building from 2D SMILES with MolSanitizer, ZINC22 ligand streaming, and pose scoring.

Use image `dnalinux/pydock:0.9.0-pip`. Local preparation, ligand building, and docking run offline; `pydock zinc` and URL-based ligand streaming need network access.

## When to Use

**Appropriate scenarios:**
- Preparing receptor grids and matching spheres from a receptor/ligand complex
- Building 3D DB2 ligand files from SMILES
- Docking local ligand libraries or streaming ZINC22 bundles
- Scoring an already placed ligand pose
- Optimizing dockfiles with known actives and decoys (`DockOpt`)

**Not suitable for:**
- Sequence or structure alignment without docking → use Biopython or via-align
- Apo structures without a binding-site reference; provide a receptor plus crystal ligand or a ligand-sized probe at the binding site
- Arbitrary Python package development; run scripts with `/pyDOCK/bin/python` inside the container only when needed

## Procedure

All commands mount the current directory at `/ftmp` and use it as the working directory. The container runs as the unprivileged user `dnalinux`; under rootless Podman keep `--userns=keep-id` so output files remain owned by you.

### 1. Prepare receptor grids and matching spheres

The image includes an example receptor/ligand pair from the upstream test suite:

- `/usr/local/share/pyDOCK/testdata/rec.pdb`
- `/usr/local/share/pyDOCK/testdata/xtal-lig.pdb`

Run the full setup from the mounted directory:

```bash
podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock blastermaster run setup \
  --rec /usr/local/share/pyDOCK/testdata/rec.pdb \
  --lig /usr/local/share/pyDOCK/testdata/xtal-lig.pdb
```

This writes `setup/dockfiles/` (grids, `matching_spheres.sph`, `INDOCK`, `rec.pdb`, `settings.yaml`) and `setup/visualization/` in the mounted directory. A standard setup takes roughly 10–30 minutes.

To customize parameters first, create the setup, edit `setup/blastermaster_config.yaml`, then run it:

```bash
podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock blastermaster new setup --rec rec.pdb --lig xtal-lig.pdb
# edit setup/blastermaster_config.yaml on the host
podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock blastermaster run setup
```

For your own complex, split the protein–ligand complex into a receptor PDB (`rec.pdb`) and a crystal ligand PDB (`xtal-lig.pdb`) in the same coordinate frame. By default `blastermaster` cleans the inputs (removes waters/hetero groups, removes and rebuilds hydrogens with `reduce`, fixes ACE/NMA caps, and renumbers). Pass `--no-clean` to use files as-is, or `--keep-het ZN MG` to retain specific hetero groups.

### 2. Build ligands from SMILES

Build a single ligand:

```bash
podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock ligand build 'CC(=O)Nc1ccc(O)cc1' -o apap.db2.gz
```

Build multiple ligands from a `.smi` file. Create the file on the host first, one `SMILES name` pair per line:

```bash
cat > ligands.smi <<'EOF'
CC(=O)Nc1ccc(O)cc1 apap
CC(=O)Oc1ccccc1C(=O)O aspirin
CN1C=NC2=C1C(=O)N(C(=O)N2C)C caffeine
EOF

podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock ligand build ligands.smi -o ligands.db2.gz -j 4
```

You can also pass multiple SMILES strings as separate positional arguments instead of a `.smi` file. `pydock ligand build` neutralizes molecules and enumerates protomers, tautomers at pH 7.4 (change with `--pH`), unspecified stereoisomers, and conformers, then assigns AMSOL charges and desolvation values with MolSanitizer. Use `--as-is` to skip protonation/tautomer enumeration. Output can be `.db2`, `.db2.gz`, `.sdf`, or `.mol2` (optionally `.gz`).

### 3. Dock ligands

Dock a local DB2 file, directory, or list into the prepared dockfiles:

```bash
podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock dock setup/dockfiles ligands.db2.gz -o docking_output/ -j 4
```

`pydock dock` accepts `.db2`/`.db2.gz`, `.db2.tgz` bundles, directories, text files listing any of those, and `s3://` or `https://` URLs (on-the-fly ZINC streaming). Outputs:

- `docking_output/scores.csv.gz` — scores and energy-term breakdown
- `docking_output/poses.mol2.gz` — docked poses in mol2 format
- `docking_output/progress.tsv` — progress/resume state

Useful options:

- `--engine fortran` — use the bundled original Fortran DOCK 3.8 executable instead of the default `numba` engine
- `--no-poses` — write scores only (useful for large screens)
- `--outdock` — also write a traditional `OUTDOCK` file
- `-j N` — number of concurrent docking workers
- `--dock-exec PATH` — use a custom DOCK executable

Docking is resumable: rerunning the exact same command continues where an interrupted run stopped. For large screens, consider `--no-poses` and monitor `scores.csv.gz`/`progress.tsv`.

Inspect compressed results without extracting them:

```bash
gzip -cd docking_output/scores.csv.gz | head -n 20
gzip -cd docking_output/poses.mol2.gz | head -n 40
```

On macOS use `gzip -cd` or `gzcat`; some `zcat` variants expect old `.Z` files.

### 4. Stream ligands from ZINC22

Query in-stock ZINC22 bundles (network required):

```bash
podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock zinc query --in-stock -o bundles.txt
```

Filter by heavy atoms, cLogP, and charge:

```bash
podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock zinc query --hac 20 --logp 1 2 --charge -1 0 1 -o bundles.txt
```

Dock the bundles directly (pyDOCK streams them from AWS by default):

```bash
podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock dock setup/dockfiles bundles.txt -o docking_output/ -j 4
```

Optionally download bundles first with `pydock zinc download bundles.txt -o bundles/`.

### 5. Score an already placed pose

```bash
podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock score setup/dockfiles pose.mol2 --db2 ligand.db2.gz
```

`--db2` supplies an existing built ligand DB2; without it pyDOCK builds the needed charges and desolvation on the fly.

### 6. Optimize grids with DockOpt (optional)

If you have actives and property-matched decoys, optimize the grid and `INDOCK` parameters:

```bash
podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock dockopt new optimize_job \
  --rec rec.pdb --lig xtal-lig.pdb \
  --actives actives.tgz --decoys decoys.tgz

podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock dockopt run optimize_job/ -j 4
```

By default DockOpt evaluates 160 configurations; each configuration takes about 10–30 minutes, so narrow the search space for local runs. Results are written to `optimize_job/results.csv`, `optimize_job/report.html`, and `optimize_job/best_retrodock_jobs/`. Slurm/SGE schedulers are available with `--scheduler slurm` or `--scheduler sge` on a cluster.

### 7. Python API (optional)

All workflows are available from Python inside the same container. For example, in the mounted working directory:

```bash
podman run --rm --userns=keep-id \
  -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  /pyDOCK/bin/python - <<'EOF'
import pydock

dockfiles = pydock.blastermaster.run("setup", receptor="rec.pdb", ligand="xtal-lig.pdb")
pydock.ligand.build("CN(C)CCc1cnc2ccccc12", "ligand.db2.gz")
pydock.dock.run(dockfiles, ["ligand.db2.gz"], out_dir="docking_output", n_jobs=4)
EOF
```

## Pitfalls

**Blastermaster needs a receptor and a crystal ligand.** Supply both PDBs in the same coordinate frame, split from the same complex. For an apo structure, place a single floating carbon atom at the desired binding-site center as `xtal-lig.pdb` (or use a cofolded/predicted complex); native apo docking is not supported by the default pipeline.

**Blastermaster is not instant.** A standard setup takes roughly 10–30 minutes and writes many intermediate files under `setup/working/`; keep the workspace mounted and wait for the final `setup/dockfiles/` copy. Check `setup/visualization/` and `setup/blastermaster_config.yaml` for diagnostics.

**`ligands.smi` is an input, not generated by pyDOCK.** Create it on the host before running `pydock ligand build ligands.smi ...`. If the file is missing inside the container, pyDOCK treats the path-like string as a literal SMILES and MolSanitizer reports `INVALID SMILES`.

**Docking requires DB2 ligands.** Build DB2 files from SMILES (`pydock ligand build`) or use `.db2.tgz` bundles/ZINC URLs. Passing a raw `.pdb` ligand file to `pydock dock` is not a valid ligand input format.

**Pose and score files are gzip-compressed.** Use `gzip -cd` or `gzcat` (or `zcat` in a standard GNU environment) to inspect them; avoid extracting large files just to view the header.

**Network access is needed only for remote data.** Local `blastermaster`, `ligand build`, and local `dock` work offline. `pydock zinc query/download` and `pydock dock` on `s3://` or `https://` URLs need outbound network; do not pass `--network=none` for those.

**Outputs go where you mount.** The container writes to its working directory (`/ftmp` here). Without `-v "$(pwd)":/ftmp` and `--rm`, results disappear with the container. Under rootless Podman keep `--userns=keep-id` to avoid permission-denied errors in the mounted directory.

**Scores are docking energy scores, not proof of binding.** Default setups are suitable for exploration; prospective campaigns benefit from careful receptor preparation, protonation/tautomer choices, and retrospective validation against known actives and decoys. See the upstream practical guide.

## Verification

Check the installed pyDOCK version and CLI:

```bash
podman run --rm dnalinux/pydock:0.9.0-pip pydock --version
podman run --rm dnalinux/pydock:0.9.0-pip pydock --help
```

The version output should be `ucsf-dock 0.9.0`. Confirm the bundled test pair is present and ligand building works:

```bash
podman run --rm dnalinux/pydock:0.9.0-pip sh -c \
  'ls -l /usr/local/share/pyDOCK/testdata/rec.pdb /usr/local/share/pyDOCK/testdata/xtal-lig.pdb'

podman run --rm --userns=keep-id -v "$(pwd)":/ftmp:Z -w /ftmp \
  dnalinux/pydock:0.9.0-pip \
  pydock ligand build 'CC(=O)Nc1ccc(O)cc1' -o /tmp/apap.db2.gz
```

After a docking run, verify outputs exist and contain the expected header and rows:

```bash
ls -l docking_output/scores.csv.gz docking_output/poses.mol2.gz
gzip -cd docking_output/scores.csv.gz | head -n 2
```

The score table should have a header with `name,source,status,rank,total,...` and one or more ligand rows.

## Key Options

| Command/option | Description |
|---|---|
| `pydock blastermaster new DIR --rec REC --lig LIG` | Create a receptor-preparation job and config |
| `pydock blastermaster run DIR` | Generate grids, matching spheres, and `INDOCK` |
| `pydock ligand build SMILES -o FILE` | Build a DB2/SDF/MOL2 ligand file from SMILES or a `.smi` file |
| `pydock ligand build FILE -j N` | Batch-build ligands from `.smi` (`SMILES name` per line) |
| `pydock dock DOCKFILES LIGANDS -o DIR -j N` | Dock ligands into prepared dockfiles |
| `--engine numba\|fortran` | Choose the Python/Numba or original Fortran DOCK 3.8 engine |
| `--no-poses` / `--outdock` | Save scores only / also write traditional `OUTDOCK` |
| `pydock zinc query` / `zinc download` | Query or download ZINC22 ligand bundles |
| `pydock score DOCKFILES POSE --db2 FILE` | Score an already placed ligand pose |
| `pydock dockopt new/run` | Optimize dockfiles with actives and decoys |

## Citation

Cite pyDOCK (`ucsf-dock`) version **0.9.0**, which includes **UCSF DOCK 3.8**:

Shoichet Lab, UCSF. pyDOCK (ucsf-dock) 0.9.0: UCSF DOCK 3.8 from Python. https://github.com/docking-org/pyDOCK

If you use ligand building, also cite MolSanitizer:

Lam, T.-P.; Pach, S.; et al. MolSanitizer. ChemRxiv 2026. https://doi.org/10.26434/chemrxiv.15010189/v1

For large-scale docking methodology, see:

Bender, B. J.; Gahbauer, S.; Luttens, A.; et al. A Practical Guide to Large-Scale Docking. Nature Protocols 16, 4799–4832 (2021). https://doi.org/10.1038/s41596-021-00597-z

Container source and build details: https://github.com/DNALinux/OmicsContainers/tree/main/containers/pyDOCK
