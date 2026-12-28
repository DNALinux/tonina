---
name: protein_figure
description: Publication-ready 3D protein and nucleic-acid structure figures with PyMOL-PUB and PyMOL 2.5.0 - journal layouts, highlights, RMSD overlays, surfaces, active sites, mutation sites, and protein-protein interfaces
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, structural-biology, protein, structure, visualization, pymol, pymol-pub, publication-figures, figures, cartoon, surface, rmsd, active-site, ppi]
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

# Protein Figures — Publication-Ready Structure Visualization

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), substitute `docker` in place of `podman` — all flags used are identical. The container runs as `root`, so under Docker on Linux outputs in the mounted directory are owned by root; add `--user $(id -u):$(id -g)` if that matters.

Generate publication-grade 3D figures of proteins and nucleic acids with **PyMOL-PUB** (Bioinformatics 2024) on top of the open-source **PyMOL 2.5.0**, from the `protein-figure` agent skill. The image bundles the skill tree, 17 parameterized rendering recipes, and a smoke test.

Use image `dnalinux/protein-figure-skill:a5208c1` (digest `sha256:ca57454c9b8a971d0cbda83bb617c6edbb41c76d13a268cd28f2a341025322c9`, `linux/amd64` only). Rendering runs offline; all inputs are local PDB files.

## When to Use

**Appropriate scenarios:**
- Journal-spec figures: Nature / Science / Cell / PNAS / ACS / Oxford / PLOS / IEEE layouts, multi-panel figures
- Highlighting regions: chains, segments, active sites, binding sites, mutation sites
- Comparing structures: RMSD overlays, expected-vs-predicted, WT-vs-mutant, conformational ensembles
- Molecular surfaces, Goodsell-style illustrations, secondary-structure colouring, residue stick close-ups
- Protein-protein interfaces (contact residues + translucent interface surfaces)

**Not suitable for:**
- Purely 2D schematics or chemical structure drawings
- Interactive 3D sessions (this is a headless batch renderer)
- Searching or downloading structures → use the `protein_structure` skill (PDB / AlphaFold DB / Foldseek)

## Procedure

All commands mount the current directory at `/ftmp` and use it as the working directory. Inputs and outputs live in the mounted directory. On arm64 hosts (Apple Silicon), the image runs under amd64 emulation: pull/run with `--platform linux/amd64` if your runtime does not select it automatically, and expect slower startup.

### 1. Inspect the bundled skill and recipes

The skill tree is inside the image at `/opt/protein-figure-skill/`: `SKILL.md` (agent instructions and PyMOL 2.5.0 API pitfalls), `templates/` (17 recipes as `.yaml` + `.py`), `templates/_registry.md` (style catalog), `smoke_test.py`, and `guides/` (English and Chinese PDF guides).

```bash
podman run --rm dnalinux/protein-figure-skill:a5208c1 protein-figure list
podman run --rm dnalinux/protein-figure-skill:a5208c1 \
  cat /opt/protein-figure-skill/templates/_registry.md
```

Copy the templates to your working directory to read and edit them:

```bash
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/protein-figure-skill:a5208c1 \
  sh -c 'cp -r /opt/protein-figure-skill/templates /ftmp/'
```

### 2. Verify the installation (optional smoke test)

Download a PDB file into the working directory, then run the smoke test. It renders four images (`smoke_default.png`, `smoke_highlight.png`, `smoke_arrow.png`, `smoke_figure.png`) and prints `OK: 4 objects verified`.

```bash
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/protein-figure-skill:a5208c1 \
  protein-figure smoke-test 1AY7.pdb
```

The wrapper accepts a bare filename and turns it into an absolute path (upstream `molpub` requires a path with a slash and a dot).

### 3. Choose and run a recipe

Copy a template script into the working directory, edit the parameters at the top (`PDB`, chains, residue numbers, colours, `SAVE_PATH`), then run it through the wrapper:

```bash
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/protein-figure-skill:a5208c1 \
  protein-figure run active_site_highlight.py
```

In every template `PDB` defaults to `"protein.pdb"`; point it at your file in the mounted directory (for example `PDB = "./1AY7.pdb"`). Residue numbers must exist in the target structure — check with `count_atoms` or the structure file before rendering.

The bundled recipes:

| Template | Scene |
|---|---|
| `nature_highlight` | Nature-style single-structure multi-chain highlight; neutral surface + highlighted segments |
| `rmsd_compare` | Dual-structure RMSD / property comparison, aligned overlay + per-residue gradient |
| `science_publication_layout` | Science full-width multi-panel publication layout (images + panels + text + widgets) |
| `pastel_cartoon_surface` | Pastel chain-coloured cartoon + milky translucent surface |
| `ss_milky_surface` | Secondary-structure pastel cartoon + neutral gray shell |
| `ss_frosted_surface` | Secondary-structure pastel cartoon + same-colour frosted surface |
| `ss_only_surface` | Secondary-structure pastel cartoon, no shell |
| `residues_only` | Key-residue stick close-up, protein hidden |
| `spectrum_resi` | Sequence-position property gradient cartoon + CA spheres (pLDDT / B-factor-like) |
| `active_site_highlight` | Active-site sticks + translucent cartoon environment + polar contact dashes |
| `distance_contact` | Residue-pair distance / polar contact callout |
| `goodsell_style` | Goodsell-style flat pastel spheres |
| `mutation_site` | Mutation site sticks + environment cartoon |
| `surface_render` | Molecular surface rendering (per-chain colour + translucency) |
| `ensemble_overlay` | NMR / MD multi-model overlay with state gradient |
| `dual_align_rmsd` | Two structures aligned on CA, RMSD + overlaid cartoon |
| `ppi_interface` | Protein-protein interface residues (sticks) + interface surface |

The three class-based recipes (`nature_highlight`, `rmsd_compare`, `science_publication_layout`) use PyMOL-PUB classes (`HighlightStructureImage`, `PropertyStructureImage`, `Figure`); the other 14 are direct `pymol2` command recipes validated on PyMOL 2.5.0.

### 4. Write a custom script (optional)

Run any Python script with the image's environment (PyMOL 2.5.0, PyMOL-PUB 1.2, numpy < 2, biopython, matplotlib, scipy, pillow):

```bash
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/protein-figure-skill:a5208c1 \
  protein-figure run my_figure.py
```

Inside a custom script use the `pymol2` API or PyMOL-PUB classes:

```python
from pymol2 import PyMOL

mol = PyMOL()
mol.start()
cmd = mol.cmd
cmd.load("./1AY7.pdb", "m", quiet=1)
if int(cmd.count_atoms("all")) == 0:
    raise SystemExit("load failed")
cmd.bg_color("white")
cmd.show("cartoon", "m")
cmd.orient("m")
cmd.ray()
cmd.png("figure.png", width=1600, height=1600, dpi=300, quiet=1)
mol.stop()
```

PyMOL-PUB direct API:

```python
from molpub import HighlightStructureImage, Figure, obtain_widget_icon
```

Read `/opt/protein-figure-skill/SKILL.md` for the full class workflow, validation checklist, and the 2.5.0 strict-API pitfalls before writing recipes from scratch.

### 5. Verify outputs

Rendered PNGs are 300 DPI (typically 1600x1600 for direct recipes; the smoke test writes 800x800, 1280x1152, 2172x1086 and 2400x2400 icons). Check that each file exists, is non-empty, and is not a blank white image (PIL check):

```bash
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/protein-figure-skill:a5208c1 \
  protein-figure python -c "
from PIL import Image
im = Image.open('/ftmp/figure.png').convert('RGB')
print(im.size, len(im.getcolors(maxcolors=10000000) or []))
"
```

A count of a few hundred or more distinct colours confirms a rendered structure; a blank render has 1-2 colours. A blank render usually means the selection matched zero atoms — check `count_atoms` after loading.

## Pitfalls

**PyMOL version is pinned to 2.5.0.** The skill requires exactly PyMOL 2.5.0 open-source. The image uses conda-forge `pymol-open-source=2.5.0` with Python 3.11 and `numpy<2`. Do not replace it with PyPI's `pymol-open-source` (3.x alphas only).

**Rendering is headless; no X server or Xvfb is needed.** PyMOL's `pymol2` API starts and ray-traces without a display using Mesa software GL. If your own wrapper tries `xvfb-run`, expect it to be unnecessary; under amd64 emulation `xvfb-run` can also stall waiting for Xvfb's readiness signal.

**`molpub` needs a path with a slash and a dot.** `protein-figure smoke-test 1AY7.pdb` handles bare filenames, but custom scripts calling `DefaultStructureImage(structure_paths=[...])` should pass `./1AY7.pdb` or an absolute path; a bare `1AY7.pdb` raises `ValueError: substring not found`.

**Do not use `import pymol` as the call layer.** PyMOL 2.5.0 strict API: use `from pymol2 import PyMOL; mol = PyMOL(); mol.start(); cmd = mol.cmd`, and finish with `mol.stop()`. `import pymol` has no `.load`.

**2.5.0 strict-API commands differ from interactive PyMOL.** Use `cmd.set_color(...)` not `cmd.set("color", ...)`; `cmd.bg_color("white")` not `set("background_color", ...)`; the first argument of `cmd.hide` must be a legal representation (`cmd.hide("hetatm")` errors); named selections reject `+`/`or` concatenation, so merge with `cmd.select` + `cmd.extend`; `spectrum` has no `bfactor` slot (use `resi` or `b`/`plddt` where supported); `surface_quality` is not supported in 2.5.0; avoid reserved object names `s1`/`s2`.

**`byres` must come after `hide`.** `cmd.hide("everything")` clears selections; select the environment (`byres (catalytic around 5) and not catalytic`) after hiding. `cmd.dist(..., mode=2)` polar contacts may be sparse on structures without hydrogens.

**Surfaces are slow to ray-trace.** A simple ray render takes seconds; recipes with molecular surfaces (`pastel_cartoon_surface`, `ss_milky_surface`, `ppi_interface`) took roughly 1-1.5 minutes each under amd64 emulation. Allow generous timeouts and avoid `--network=none` only if you need no network at all — rendering itself is offline.

**Outputs go where you mount.** Without `-v "$(pwd)":/ftmp` and `-w /ftmp`, files are written inside the container and disappear with `--rm`. Use `--rm` and mount the directory that should receive the PNGs.

**Image is `linux/amd64` only.** conda-forge publishes no PyMOL 2.5.0 build for `linux-aarch64`; arm64 hosts need emulation. Startup is noticeably slower under emulation than native x86.

## Verification

Check the image labels, the bundled skill, and the wrapper commands:

```bash
podman run --rm dnalinux/protein-figure-skill:a5208c1 protein-figure list
podman run --rm dnalinux/protein-figure-skill:a5208c1 \
  protein-figure python -c "from pymol2 import PyMOL; from molpub import HighlightStructureImage; print('OK')"
podman run --rm dnalinux/protein-figure-skill:a5208c1 \
  sh -c 'ls /opt/protein-figure-skill /opt/protein-figure-skill/templates'
```

Run the smoke test on a real PDB (for example 1AY7 from RCSB):

```bash
podman run --rm -v "$(pwd)":/ftmp -w /ftmp dnalinux/protein-figure-skill:a5208c1 \
  protein-figure smoke-test 1AY7.pdb
ls -l smoke_default.png smoke_highlight.png smoke_arrow.png smoke_figure.png
```

Expected output ends with `OK: 4 objects verified`, and the four PNGs are non-empty (the structure images have thousands of distinct colours; `smoke_arrow.png` is a 2-colour black arrow icon).

## Key Options

| Command | Description |
|---|---|
| `protein-figure list` | List the 17 bundled template recipes |
| `protein-figure smoke-test PDB` | Run the skill smoke test; writes 4 PNGs to the working directory |
| `protein-figure run SCRIPT [ARGS...]` | Run a template or custom script with the environment's Python |
| `protein-figure python ARGS...` | Run the environment's Python directly (for `-c` snippets, PIL checks) |

Container paths: skill tree `/opt/protein-figure-skill/`, templates `/opt/protein-figure-skill/templates/`, guides `/opt/protein-figure-skill/guides/`.

## Citation

PyMOL-PUB (and the `protein-figure` skill built on it):

Chen, Y.; Zhang, H.; Wang, W.; Shen, Y.; Ping, Z. Rapid generation of high-quality structure figures for publication with PyMOL-PUB. *Bioinformatics* **40**(3), btae139 (2024). https://doi.org/10.1093/bioinformatics/btae139

The PyMOL Molecular Graphics System, Version 2.5.0. Schrödinger, LLC. Open-source PyMOL: https://github.com/schrodinger/pymol-open-source

Skill repository: https://github.com/WUWeifeng710/protein-figure-skill

Container source and build details: https://github.com/DNALinux/OmicsContainers/tree/main/containers/protein-figure-skill
