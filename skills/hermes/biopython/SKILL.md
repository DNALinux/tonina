---
name: biopython
description: Comprehensive Python toolkit for molecular biology - sequence manipulation, file parsing, BLAST, phylogenetics, and structural bioinformatics
version: 1.1.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, python, sequences, blast, phylogenetics, pdb, entrez, alignment, motifs]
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

# Biopython - Computational Molecular Biology in Python

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Biopython is a comprehensive set of freely available Python tools for biological computation: sequence manipulation, file I/O, database access, structural bioinformatics, phylogenetics, and more. Tonina runs it from the `dnalinux/biopython` image, which ships **Biopython 1.89** on **Python 3.13** already installed at `/biopython/bin/python`. There is nothing to `pip install`; invoke that interpreter directly.

## When to Use

- Working with biological sequences (DNA, RNA, or protein)
- Reading, writing, or converting file formats (FASTA, GenBank, FASTQ, PDB, mmCIF, etc.)
- Accessing NCBI databases (GenBank, PubMed, Protein, Gene, etc.) via Entrez
- Running BLAST searches or parsing BLAST results
- Running pairwise or multiple sequence alignments
- Analyzing protein structures from PDB/mmCIF files
- Creating, manipulating, or visualizing phylogenetic trees
- Finding sequence motifs or analyzing motif patterns
- Calculating sequence statistics (GC content, molecular weight, melting temperature, etc.)
- Restriction enzyme analysis, bacterial population genetics (GenePop), or clustering
- Batch processing and custom molecular-biology pipelines

## Core Capabilities

1. **Sequence Handling** — `Bio.Seq` and `Bio.SeqIO` for sequence manipulation and file I/O
2. **Alignment Analysis** — `Bio.Align` and `Bio.AlignIO` for pairwise and multiple sequence alignments
3. **Database Access** — `Bio.Entrez` for programmatic access to NCBI databases
4. **BLAST Operations** — `Bio.Blast` for running and parsing BLAST searches
5. **Structural Bioinformatics** — `Bio.PDB` for working with 3D protein structures
6. **Phylogenetics** — `Bio.Phylo` for phylogenetic tree manipulation and visualization
7. **Advanced Features** — motifs, population genetics, sequence utilities, restriction analysis, clustering, genome diagrams

## Setup

The container needs no setup to import Biopython. Entrez and web BLAST need network access (the default container network is fine; do **not** pass `--network=none`) and a contact email.

For NCBI database access, always set your email address (required by NCBI policy). For reusable software, set a stable `Entrez.tool` value and register the tool/email with NCBI. For higher rate limits (10 req/s instead of 3 req/s), read only `NCBI_API_KEY` from the environment — never hardcode keys or load unrelated environment variables:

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

## Procedure

All snippets run with `/biopython/bin/python` inside `dnalinux/biopython`. Add `-v "$(pwd)":/ftmp -w /ftmp` when the script reads or writes files in the working directory: the examples below show it where files are used, and omit it for pure computation.

### 1. Read and parse FASTA files

```bash
podman run --rm -i dnalinux/biopython -v "$(pwd)":/ftmp -w /ftmp /biopython/bin/python - << 'EOF'
from Bio import SeqIO

for record in SeqIO.parse("sequences.fasta", "fasta"):
    print(f"{record.id}: {len(record.seq)} bp")
EOF
```

`SeqIO.parse` is a lazy iterator: use it for large files so one record is in memory at a time. If you open a handle yourself, consume the iterator while the handle is still open:

```python
with open("file.fasta") as handle:
    for record in SeqIO.parse(handle, "fasta"):
        print(record.id)
```

### 2. Convert GenBank to FASTA

```bash
podman run --rm -i dnalinux/biopython -v "$(pwd)":/ftmp -w /ftmp /biopython/bin/python - << 'EOF'
from Bio import SeqIO

SeqIO.convert("input.gb", "genbank", "output.fasta", "fasta")
EOF
```

Common format strings: `"fasta"`, `"genbank"`, `"fastq"`, `"clustal"`, `"phylip"`, `"nexus"`.

### 3. Sequence utilities: GC, molecular weight, melting temperature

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

### 4. Translate a coding sequence

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio.Seq import Seq

coding = Seq("ATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG")
print(coding.translate(table=1))
# For a complete, validated CDS (start/stop checked):
# protein = coding.translate(table=1, cds=True)
EOF
```

Use the appropriate genetic code table for the organism; `cds=True` validates start/stop codons and raises when they are missing.

### 5. Search PubMed via Entrez

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import Entrez
Entrez.email = "your.email@example.com"

handle = Entrez.esearch(db="pubmed", term="biopython", retmax=10)
results = Entrez.read(handle)
handle.close()
print(f"Found {results['Count']} results")
EOF
```

### 6. Fetch a sequence from GenBank

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import Entrez, SeqIO

Entrez.email = "your.email@example.com"
Entrez.tool = "your_tool_name"

handle = Entrez.efetch(db="nucleotide", id="EU490707", rettype="gb", retmode="text")
record = SeqIO.read(handle, "genbank")
handle.close()

print(f"Description: {record.description}")
print(f"Sequence length: {len(record.seq)}")
EOF
```

### 7. Run BLAST search

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio.Blast import NCBIWWW, NCBIXML

NCBIWWW.email = "your.email@example.com"
NCBIWWW.tool = "your_tool_name"

result_handle = NCBIWWW.qblast("blastn", "nt", "ATCGATCGATCG")
blast_record = NCBIXML.read(result_handle)

for alignment in blast_record.alignments[:5]:
    print(f"{alignment.title}: E-value={alignment.hsps[0].expect}")
EOF
```

### 8. BLAST and fetch the top hits

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio.Blast import NCBIWWW, NCBIXML
from Bio import Entrez, SeqIO

Entrez.email = "your.email@example.com"
sequence = "ATCGATCGATCG"

result_handle = NCBIWWW.qblast("blastn", "nt", sequence)
blast_record = NCBIXML.read(result_handle)

accessions = [aln.accession for aln in blast_record.alignments[:5]]
for acc in accessions:
    handle = Entrez.efetch(db="nucleotide", id=acc, rettype="fasta", retmode="text")
    record = SeqIO.read(handle, "fasta")
    handle.close()
    print(f">{record.description}")
EOF
```

### 9. Pairwise alignment

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import Align

aligner = Align.PairwiseAligner()
aligner.mode = "global"
alignments = aligner.align("ACCGGT", "ACGGT")
print(alignments[0])
EOF
```

In Biopython 1.86+ the default `gap_score` changed from `0` to `-1`, so fewer tie alignments are returned; set `aligner.gap_score = 0` to restore the old behavior. Use `aligner.substitution_matrix` to load a scoring matrix such as BLOSUM62 for protein alignments.

### 10. Read a multiple alignment and build a phylogenetic tree

```bash
podman run --rm -i dnalinux/biopython -v "$(pwd)":/ftmp -w /ftmp /biopython/bin/python - << 'EOF'
from Bio import AlignIO, Phylo
from Bio.Phylo.TreeConstruction import DistanceCalculator, DistanceTreeConstructor

alignment = AlignIO.read("alignment.fasta", "fasta")

calculator = DistanceCalculator("identity")
distance_matrix = calculator.get_distance(alignment)

constructor = DistanceTreeConstructor()
tree = constructor.nj(distance_matrix)  # or constructor.upgma(distance_matrix)

Phylo.draw_ascii(tree)
EOF
```

### 11. Read and visualize a phylogenetic tree

```bash
podman run --rm -i dnalinux/biopython -v "$(pwd)":/ftmp -w /ftmp /biopython/bin/python - << 'EOF'
from Bio import Phylo

tree = Phylo.read("tree.nwk", "newick")
Phylo.draw_ascii(tree)

distance = tree.distance("Species_A", "Species_B")
print(f"Distance: {distance:.3f}")
EOF
```

`Bio.Phylo` also reads/writes NEXUS and phyloXML, and supports pruning, rerooting, ladderizing and consensus trees.

### 12. Parse PDB structures

```bash
podman run --rm -i dnalinux/biopython -v "$(pwd)":/ftmp -w /ftmp /biopython/bin/python - << 'EOF'
from Bio.PDB import PDBParser

parser = PDBParser(QUIET=True)
structure = parser.get_structure("1crn", "1crn.pdb")

chain = structure[0]["A"]
distance = chain[10]["CA"] - chain[20]["CA"]
print(f"Distance: {distance:.2f} Å")
EOF
```

Use `MMCIFParser` for mmCIF files. Structures follow the SMCRA hierarchy: Structure → Model → Chain → Residue → Atom. `Bio.PDB` can also compute angles/dihedrals, superpose structures and calculate RMSD; secondary-structure assignment (DSSP) needs the external `mkdssp` executable, which is not in this image.

### 13. Restriction analysis

```bash
podman run --rm -i dnalinux/biopython /biopython/bin/python - << 'EOF'
from Bio import Restriction
from Bio.Seq import Seq

seq = Seq("GAATTCAAGCTTGGATCC")
print(Restriction.EcoRI.site)
print(Restriction.EcoRI.search(seq))  # positions are 1-based
EOF
```

### 14. Motif analysis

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

### 15. Batch sequence analysis pipeline

```bash
podman run --rm -i dnalinux/biopython -v "$(pwd)":/ftmp -w /ftmp /biopython/bin/python - << 'EOF'
from Bio import SeqIO
from Bio.SeqUtils import gc_fraction

for record in SeqIO.parse("sequences.fasta", "fasta"):
    gc = gc_fraction(record.seq)
    length = len(record.seq)
    # Translate only a validated coding sequence with known frame and code:
    # protein = record.seq.translate(table=1, cds=True)
    print(f"{record.id}: {length} bp, GC={gc:.2%}")
EOF
```

### 16. Advanced modules

The image also includes `Bio.PopGen` (GenePop file parsing; population statistics need external software), `Bio.Cluster` (k-means and hierarchical clustering) and `Bio.Graphics.GenomeDiagram` (genome diagrams). GenomeDiagram requires ReportLab, which is **not** installed in `dnalinux/biopython`, and Matplotlib is not installed either, so stick to text/ASCII output in this container.

## Best Practices

1. Import modules explicitly (`from Bio import SeqIO, Entrez`, `from Bio.Seq import Seq`).
2. Always set `Entrez.email` before using NCBI services, and `Entrez.tool` for reusable code; load only `NCBI_API_KEY` from the environment if present.
3. Use the appropriate file format string and validate files before parsing.
4. Close handles after use or use context managers; consume lazy `SeqIO.parse` iterators while the handle is open.
5. Use iterators for large files instead of loading everything into memory.
6. Cache downloaded data and test with small datasets before processing large files.
7. Respect NCBI rate limits — API key, registered tool/email, and Entrez history/batching for large jobs.
8. Use the right genetic code table for translation, and document analysis parameters for reproducibility.
9. Handle missing data gracefully — not every record has every field.

## Pitfalls

**Entrez requires email:**
Always set `Entrez.email` before using NCBI services. This is required by NCBI policy. A logging-configuration warning is a separate issue.

**API key for rate limits:**
Without an API key, rate is limited to 3 requests/second. With a key, it increases to 10/second. Pass it with `-e NCBI_API_KEY="$NCBI_API_KEY"` and read it with `os.environ.get("NCBI_API_KEY")`; never hardcode it.

**Handle network errors:**
Entrez calls can fail. Wrap them in try/except for `HTTPError` and check identifiers for HTTP 400 responses:

```python
from urllib.error import HTTPError

try:
    handle = Entrez.efetch(db="nucleotide", id=accession)
except HTTPError as e:
    print(f"Error: {e}")
```

**Close file handles:**
Use context managers (`with open(...)`) to ensure handles are closed.

**`ValueError: EOF` when parsing:**
The file format does not match the format string (for example, parsing a GenBank file as FASTA).

**Alignment fails with "sequences are not the same length":**
Sequences must be aligned before using `AlignIO` or constructing a `MultipleSeqAlignment`.

**BLAST via web service is slow:**
For large-scale searches use local BLAST or cache the results. Web BLAST needs network access and a contact email.

**`PDBParser(QUIET=True)` only hides warnings:**
It does not repair or validate a structure. Inspect warnings for missing or disordered atoms and duplicate residue identifiers before suppressing them.

**Removed modules (Biopython 1.86+):**
`Bio.HMM`, `Bio.MarkovModel` and `Bio.Application` no longer exist. Use `hmmlearn` for HMMs and the standard library `subprocess` module instead of `Bio.Application` CLI wrappers.

**`PairwiseAligner` gap score default changed in 1.86:**
The default `gap_score` changed from `0` to `-1`, eliminating trivial tie alignments. Set `aligner.gap_score = 0` to restore the old behavior.

**Optional plotting libraries are absent:**
`ReportLab` (needed by GenomeDiagram) and `Matplotlib` are not installed in `dnalinux/biopython`; use ASCII output such as `Phylo.draw_ascii`.

## Verification

```bash
# Test Biopython installation
podman run --rm dnalinux/biopython /biopython/bin/python -c "from Bio import SeqIO; print('OK')"

# Check version (expect 1.89)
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

Cock PJA, Antao T, Chang JT, Chapman BA, Cox CJ, Dalke A, Friedberg I, Hamelryck T, Kauff F, Wilczyński B, de Hoon MJL. Biopython: freely available Python tools for computational molecular biology and bioinformatics. Bioinformatics 25(11): 1422–1423 (2009). https://doi.org/10.1093/bioinformatics/btp163
