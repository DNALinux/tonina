---
name: biopython
description: Comprehensive molecular biology toolkit. Use for sequence manipulation, file parsing (FASTA/GenBank/PDB), phylogenetics, and programmatic NCBI/PubMed access (Bio.Entrez). Best for batch processing, custom bioinformatics pipelines, BLAST automation. For quick lookups use gget; for multi-service integration use bioservices.
allowed-tools: Read Write Edit Bash
compatibility: Requires Python 3.10+, NumPy, and Biopython. Entrez and web BLAST examples require network access; local BLAST/MUSCLE examples require those command-line tools installed separately.
license: Biopython License Agreement
metadata:
  openclaw:
    emoji: "🧬"
    requires:
      bins: ["podman"]
    install:
      - id: apt
        kind: apt
        package: podman
        bins: ["podman"]
        label: "Install Podman"
    envVars:
    - name: NCBI_EMAIL
      required: false
      description: Email for NCBI Entrez identification (required by NCBI policy for Entrez calls).
    - name: NCBI_API_KEY
      required: false
      description: NCBI API key to raise Entrez rate limits.
---

# Biopython: Computational Molecular Biology in Python

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Biopython is a comprehensive set of freely available Python tools for biological computation. It provides functionality for sequence manipulation, file I/O, database access, structural bioinformatics, phylogenetics, and many other bioinformatics tasks. The `dnalinux/biopython` image ships **Biopython 1.88** on **Python 3.13**, pre-installed at `/biopython/bin/python` — call that interpreter directly, there is nothing to pip install.

# Biopython Task Router

Select a specific operational path to jump directly to its complete configuration and parameters:

- **Sequence Operations**
  - [Read and Parse FASTA] -- see heading "Workflow: Read and parse FASTA files with Bio.SeqIO"
  - [Convert GenBank to FASTA] -- see heading "Workflow: Format Conversion (GenBank to FASTA)"
  - [Sequence Utilities (GC, MW, Tm)] -- see heading "Workflow: Sequence utilities with Bio.SeqUtils"
  - [Translate DNA Sequence] -- see heading "Workflow: Translate a coding sequence with Bio.Seq"
- **Alignment Analysis**
  - [Pairwise Alignment] -- see heading "Workflow: Pairwise Alignment with Bio.Align"
  - [Build Tree from Alignment] -- see heading "Pattern 4: Build Phylogenetic Tree from Sequences"
- **Database Access**
  - [Search PubMed via Entrez] -- see heading "Workflow: Search PubMed and fetch records with Bio.Entrez"
  - [Fetch GenBank Sequence] -- see heading "Pattern 1: Fetch Sequence from GenBank"
- **BLAST Operations**
  - [Run BLAST Search] -- see heading "Workflow: Run BLAST Search and Display top hits with Bio.Blast"
  - [BLAST and Fetch Top Hits] -- see heading "Pattern 3: BLAST and Fetch Top Hits"
- **Structural Bioinformatics**
  - [Parse PDB Structure] -- see heading "Workflow: Parse protein structures and Calculate distance between alpha carbons with Bio.PDB"
- **Phylogenetics**
  - [Read and Visualize Tree] -- see heading "Workflow: Read and visualize tree with Bio.Phylo"
- **Advanced Features**
  - [Restriction Analysis] -- see heading "Workflow: Restriction analysis with Bio.Restriction"
  - [Motif Analysis] -- see heading "Workflow: Motif analysis with Bio.motifs"

## When to Use This Skill

Use this workflow when you have:
- Working with biological sequences (DNA, RNA, or protein)
- Reading, writing, or converting biological file formats (FASTA, GenBank, FASTQ, PDB, mmCIF, etc.)
- Accessing NCBI databases (GenBank, PubMed, Protein, Gene, etc.) via Entrez
- Running BLAST searches or parsing BLAST results
- Performing sequence alignments (pairwise or multiple sequence alignments)
- Analyzing protein structures from PDB files
- Creating, manipulating, or visualizing phylogenetic trees
- Finding sequence motifs or analyzing motif patterns
- Calculating sequence statistics (GC content, molecular weight, melting temperature, etc.)
- Performing structural bioinformatics tasks
- Restriction enzyme analysis, bacterial population genetics (GenePop), or clustering
- Any other computational molecular biology task

## Input Types

- `.fasta` for FASTA operations like reading and parsing FASTA files with Bio.SeqIO
- `.gb` for GenBank operations like converting GenBank file to FASTA file with Bio.SeqIO
- `.nwk` for Phylogenetic tree operations like reading and visualizing phylogenetic tree with Bio.Phylo
- `.pdb` / `.cif` for structure operations with Bio.PDB

## Installation and Setup

- Note: Biopython is already pre-installed inside the virtual environment (/biopython/bin/python) within the dnalinux/biopython image. Do not install it yourself; run scripts with `/biopython/bin/python`.

Entrez and web BLAST need network access (the default container network is fine; do **not** pass `--network=none`). For NCBI database access, always set your email address (required by NCBI). For reusable software, set a stable `Entrez.tool` value and register the tool/email with NCBI. For higher rate limits (10 req/s instead of 3 req/s), read only `NCBI_API_KEY` from the environment — do not hardcode keys or load unrelated environment variables:

```bash
podman run --rm -i -e NCBI_API_KEY="$NCBI_API_KEY" dnalinux/biopython /biopython/bin/python - << 'EOF'
import os
from Bio import Entrez

Entrez.email = "your.email@example.com"  # required — use your real email
Entrez.tool = "your_tool_name"  # optional but recommended for reusable software

# Optional: register at https://www.ncbi.nlm.nih.gov/account/settings/
if api_key := os.environ.get("NCBI_API_KEY"):
    Entrez.api_key = api_key
EOF
```

## General Workflow Guidelines

### Writing Biopython Code

Follow these principles when writing Biopython code:

1. **Import modules explicitly**
```python
from Bio import SeqIO, Entrez
from Bio.Seq import Seq
```

2. **Set Entrez email** when using NCBI databases; load only `NCBI_API_KEY` from the environment if present
```python
import os
from Bio import Entrez

Entrez.email = "your.email@example.com"
Entrez.tool = "your_tool_name"
if api_key := os.environ.get("NCBI_API_KEY"):
    Entrez.api_key = api_key
```

3. **Use appropriate file formats** - Check which format best suits the task
- Common formats: "fasta", "genbank", "fastq", "clustal", "phylip", "nexus"

4. **Validate files before parsing** - A format mismatch raises `ValueError: EOF` or similar

5. **Handle files properly** - Close handles after use or use context managers, and consume lazy iterators while the handle is open
```python
with open("file.fasta") as handle:
    for record in SeqIO.parse(handle, "fasta"):
        print(record.id)
```

6. **Use iterators for large files** - Avoid loading everything into memory
```python
for record in SeqIO.parse("large_file.fasta", "fasta"):
    print(record.id)  # Process one record at a time
```

7. **Handle errors gracefully** - Network operations and file parsing can fail
```python
from urllib.error import HTTPError

try:
    handle = Entrez.efetch(db="nucleotide", id=accession)
except HTTPError as e:
    print(f"Error: {e}")
```

8. **Cache downloaded data and respect rate limits** - Don't repeat the same download; use API key, registered tool/email and Entrez history/batching for large jobs.

9. **Test with small datasets, use the right genetic code table, and document analysis parameters** for reproducibility.

10. **Reference Common Patterns if necessary**

## Workflows

### Workflow: Read and parse FASTA files with Bio.SeqIO

### Step 1- Read and parse FASTA files with Bio.SeqIO

```bash
podman run --rm -i -v "$(pwd)":/ftmp -w /ftmp dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import SeqIO

# Read sequences from FASTA file
for record in SeqIO.parse("sequences.fasta", "fasta"):
    print(f"{record.id}: {len(record.seq)} bp")
EOF
```

### Workflow: Format Conversion (GenBank to FASTA)

### Step 1: Format Conversion (GenBank to FASTA)

```bash
podman run --rm -i -v "$(pwd)":/ftmp -w /ftmp dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import SeqIO

# Convert GenBank to FASTA
SeqIO.convert("input.gb", "genbank", "output.fasta", "fasta")
EOF
```

### Workflow: Sequence utilities with Bio.SeqUtils

### Step 1: GC content, molecular weight, melting temperature and reverse complement

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio.Seq import Seq
from Bio.SeqUtils import gc_fraction, molecular_weight
from Bio.SeqUtils import MeltingTemp as mt

seq = Seq("ATCGATCGATCG")
print(f"GC content: {gc_fraction(seq):.2%}")
print(f"Molecular weight: {molecular_weight(seq, seq_type='DNA'):.2f} g/mol")
print(f"Melting temp: {mt.Tm_NN(seq):.1f} C")
print(f"Reverse complement: {seq.reverse_complement()}")
EOF
```

### Workflow: Translate a coding sequence with Bio.Seq

### Step 1: Translate DNA

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio.Seq import Seq

coding = Seq("ATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG")
print(coding.translate(table=1))
# For a complete, validated CDS (start/stop checked):
# protein = coding.translate(table=1, cds=True)
EOF
```

Choose the genetic code table appropriate to the organism. `cds=True` validates start/stop codons and raises when they are missing.

### Workflow: Pairwise Alignment with Bio.Align

### Step 1: Pairwise Alignment with Bio.Align

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import Align

# Pairwise alignment
aligner = Align.PairwiseAligner()
aligner.mode = "global"
alignments = aligner.align("ACCGGT", "ACGGT")
print(alignments[0])
EOF
```

In Biopython 1.86+ the default `gap_score` changed from `0` to `-1`, returning fewer tie alignments; set `aligner.gap_score = 0` to restore the old behavior. Use `aligner.substitution_matrix` for scoring matrices such as BLOSUM62.

### Workflow: Search PubMed and fetch records with Bio.Entrez

### Step 1: Search PubMed and fetch records with Bio.Entrez

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import Entrez
Entrez.email = "your.email@example.com"

# Search PubMed
handle = Entrez.esearch(db="pubmed", term="biopython", retmax=10)
results = Entrez.read(handle)
handle.close()
print(f"Found {results['Count']} results")
EOF
```

### Workflow: Run BLAST Search and Display top hits with Bio.Blast

### Step 1: Run BLAST Search and Display top hits with Bio.Blast

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio.Blast import NCBIWWW, NCBIXML

NCBIWWW.email = "your.email@example.com"
NCBIWWW.tool = "your_tool_name"

# Run BLAST search
result_handle = NCBIWWW.qblast("blastn", "nt", "ATCGATCGATCG")
blast_record = NCBIXML.read(result_handle)

# Display top hits
for alignment in blast_record.alignments[:5]:
    print(f"{alignment.title}: E-value={alignment.hsps[0].expect}")
EOF
```

### Workflow: Parse protein structures and Calculate distance between alpha carbons with Bio.PDB

### Step 1: Parse protein structures and Calculate distance between alpha carbons with Bio.PDB

```bash
podman run --rm -i -v "$(pwd)":/ftmp -w /ftmp dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio.PDB import PDBParser

# Parse structure
parser = PDBParser(QUIET=True)
structure = parser.get_structure("1crn", "1crn.pdb")

# Calculate distance between alpha carbons
chain = structure[0]["A"]
distance = chain[10]["CA"] - chain[20]["CA"]
print(f"Distance: {distance:.2f} Å")
EOF
```

Use `MMCIFParser` for mmCIF files. Structures follow the SMCRA hierarchy: Structure → Model → Chain → Residue → Atom. `QUIET=True` only hides warnings; it does not repair or validate the structure. Secondary-structure assignment (DSSP) needs the external `mkdssp` executable, which is not in this image.

### Workflow: Read and visualize tree with Bio.Phylo

### Step 1: Read and visualize tree with Bio.Phylo

```bash
podman run --rm -i -v "$(pwd)":/ftmp -w /ftmp dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import Phylo

# Read and visualize tree
tree = Phylo.read("tree.nwk", "newick")
Phylo.draw_ascii(tree)

# Calculate distance
distance = tree.distance("Species_A", "Species_B")
print(f"Distance: {distance:.3f}")
EOF
```

`Bio.Phylo` also reads/writes NEXUS and phyloXML, and supports pruning, rerooting, ladderizing and consensus trees.

### Workflow: Restriction analysis with Bio.Restriction

### Step 1: Find restriction enzyme sites

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import Restriction
from Bio.Seq import Seq

seq = Seq("GAATTCAAGCTTGGATCC")
print(Restriction.EcoRI.site)
print(Restriction.EcoRI.search(seq))  # positions are 1-based
EOF
```

### Workflow: Motif analysis with Bio.motifs

### Step 1: Create a motif and find its consensus

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import motifs
from Bio.Seq import Seq

instances = [Seq("TATAA"), Seq("TATCA"), Seq("TATAA")]
m = motifs.create(instances)
print(m.consensus)
print(m.counts)
EOF
```

### Workflow: Advanced modules

- **`Bio.PopGen`** — GenePop file parsing; population statistics need external software.
- **`Bio.Cluster`** — k-means and hierarchical clustering.
- **`Bio.Graphics.GenomeDiagram`** — genome diagrams; requires ReportLab, which is **not** installed in `dnalinux/biopython`. Matplotlib is not installed either, so stick to text/ASCII output in this container.

## Common Patterns

### Pattern 1: Fetch Sequence from GenBank

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import Entrez, SeqIO

Entrez.email = "your.email@example.com"
Entrez.tool = "your_tool_name"

# Fetch sequence
handle = Entrez.efetch(db="nucleotide", id="EU490707", rettype="gb", retmode="text")
record = SeqIO.read(handle, "genbank")
handle.close()

print(f"Description: {record.description}")
print(f"Sequence length: {len(record.seq)}")
EOF
```

### Pattern 2: Sequence Analysis Pipeline

```bash
podman run --rm -i -v "$(pwd)":/ftmp -w /ftmp dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import SeqIO
from Bio.SeqUtils import gc_fraction

for record in SeqIO.parse("sequences.fasta", "fasta"):
    # Calculate statistics
    gc = gc_fraction(record.seq)
    length = len(record.seq)

    # Translate only a validated coding sequence with known frame and code.
    # For a complete CDS: protein = record.seq.translate(table=1, cds=True)

    print(f"{record.id}: {length} bp, GC={gc:.2%}")
EOF
```

### Pattern 3: BLAST and Fetch Top Hits

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio.Blast import NCBIWWW, NCBIXML
from Bio import Entrez, SeqIO

Entrez.email = "your.email@example.com"
sequence = "ATCGATCGATCG"

# Run BLAST
result_handle = NCBIWWW.qblast("blastn", "nt", sequence)
blast_record = NCBIXML.read(result_handle)

# Get top hit accessions
accessions = [aln.accession for aln in blast_record.alignments[:5]]

# Fetch sequences
for acc in accessions:
    handle = Entrez.efetch(db="nucleotide", id=acc, rettype="fasta", retmode="text")
    record = SeqIO.read(handle, "fasta")
    handle.close()
    print(f">{record.description}")
EOF
```

### Pattern 4: Build Phylogenetic Tree from Sequences

```bash
podman run --rm -i -v "$(pwd)":/ftmp -w /ftmp dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import AlignIO, Phylo
from Bio.Phylo.TreeConstruction import DistanceCalculator, DistanceTreeConstructor

# Read alignment
alignment = AlignIO.read("alignment.fasta", "fasta")

# Calculate distances
calculator = DistanceCalculator("identity")
dm = calculator.get_distance(alignment)

# Build tree (constructor.nj(dm) or constructor.upgma(dm))
constructor = DistanceTreeConstructor()
tree = constructor.nj(dm)

# Visualize
Phylo.draw_ascii(tree)
EOF
```

## Pitfalls

- **Entrez requires email** — always set `Entrez.email` before NCBI calls (NCBI policy). A logging-configuration warning is a separate issue.
- **API key rate limits** — 3 requests/second without a key, 10/second with one. Pass with `-e NCBI_API_KEY="$NCBI_API_KEY"`; never hardcode it.
- **Network errors** — wrap Entrez calls in try/except for `HTTPError`; HTTP 400 usually means an invalid or malformed accession.
- **`ValueError: EOF` when parsing** — file content doesn't match the format string.
- **"sequences are not the same length"** — sequences must be aligned before `AlignIO` or `MultipleSeqAlignment`.
- **Slow web BLAST** — use local BLAST for large-scale searches, or cache results.
- **Removed modules (Biopython 1.86+)** — `Bio.HMM`, `Bio.MarkovModel` and `Bio.Application` no longer exist. Use `hmmlearn` for HMMs and the standard library `subprocess` instead of `Bio.Application`.
- **`PairwiseAligner` gap score default changed in 1.86** — default is now `-1` instead of `0`; set `aligner.gap_score = 0` for the old behavior.
- **Optional libraries absent** — ReportLab (GenomeDiagram) and Matplotlib are not installed in `dnalinux/biopython`; use ASCII output such as `Phylo.draw_ascii`.

## Verification

```bash
# Test Biopython installation
podman run --rm dnalinux/biopython /biopython/bin/python -c "from Bio import SeqIO; print('OK')"

# Check version (expect 1.88)
podman run --rm dnalinux/biopython /biopython/bin/python -c "import Bio; print(Bio.__version__)"

# Quick sequence utility check
podman run --rm dnalinux/biopython /biopython/bin/python -c "from Bio.SeqUtils import gc_fraction; from Bio.Seq import Seq; print(gc_fraction(Seq('ATCG')))"
```

## Key Modules

| Module | Purpose |
|--------|---------|
| `Bio.Seq` | Sequence objects, transcription, translation, reverse complement |
| `Bio.SeqIO` | Read/write sequence files |
| `Bio.AlignIO` | Read/write alignments |
| `Bio.Entrez` | NCBI database access |
| `Bio.Blast` | BLAST searches and parsing |
| `Bio.Align` | Pairwise alignments |
| `Bio.PDB` | Protein structures |
| `Bio.Phylo` | Phylogenetic trees |
| `Bio.SeqUtils` | Sequence utilities (GC, MW, melting temperature, etc.) |
| `Bio.motifs` | Motif finding and analysis |
| `Bio.Restriction` | Restriction enzyme sites |
| `Bio.PopGen` | GenePop population genetics files |
| `Bio.Cluster` | Clustering (k-means, hierarchical) |
| `Bio.Graphics.GenomeDiagram` | Genome diagrams (needs ReportLab, not in image) |

## Additional Resources

- Official documentation: https://biopython.org/docs/latest/
- Tutorial: https://biopython.org/docs/latest/Tutorial/
- GitHub: https://github.com/biopython/biopython
- Release notes: https://github.com/biopython/biopython/blob/master/NEWS.rst
- Deprecated APIs: https://github.com/biopython/biopython/blob/master/DEPRECATED.rst
- Mailing list: biopython@biopython.org

## Citation

If the user asks for a citation for biopython, provide the following:

Biopython skill for Scientific Agent Skills, version 1.2.
K-Dense Inc. (2026).
https://github.com/K-Dense-AI/scientific-agent-skills/tree/main/skills/biopython

Peter J. A. Cock, Tiago Antao, Jeffrey T. Chang, Brad A. Chapman, Cymon J. Cox, Andrew Dalke, Iddo Friedberg, Thomas Hamelryck, Frank Kauff, Bartek Wilczyński, Michiel J. L. de Hoon: Biopython: freely available Python tools for computational molecular biology and bioinformatics. Bioinformatics 25 (11), 1422–1423 (2009). https://doi.org/10.1093/bioinformatics/btp163

## Credits

Adapted from the [Biopython skill](https://github.com/K-Dense-AI/scientific-agent-skills/tree/main/skills/biopython) of Scientific Agent Skills. Copyright (c) 2025 K-Dense Inc., used under the MIT License. The full notice is in [LICENSE-K-Dense.txt](LICENSE-K-Dense.txt).
