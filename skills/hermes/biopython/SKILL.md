---
name: biopython
description: Comprehensive Python toolkit for molecular biology - sequence manipulation, file parsing, BLAST, phylogenetics, and structural bioinformatics
version: 1.3.0
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, python, sequences, blast, phylogenetics, pdb, entrez, alignment, motifs]
    category: bioinformatics
    requires_toolsets: [terminal]
---


## In Tonina

Tonina chat has no host terminal. Do not run the `podman` commands below there,
or ask the user to. Use `propose_analysis` with one of these Biopython tools.
`list_tools` gives the `tool_version_id`, and `get_tool` gives all parameters.

| Version | Use it to | Input | Main parameters |
|---|---|---|---|
| `1.89` | Get sequence statistics | `sequences` (FASTA, FASTQ) | none |
| `1.89-seq-utils` | Get GC content, molecular weight and melting temperature | `sequences` | none |
| `1.89-convert` | Convert sequence or alignment formats | `input` | `input_format`, `output_format` |
| `1.89-translate` | Translate DNA or RNA to protein | `sequences` | `table`, `cds`, `to_stop` |
| `1.89-align` | Align two sequences (first record of each file) | `query`, `target` | `mode`, scores |
| `1.89-tree` | Build a tree from sequences that are already aligned | `alignment` | `input_format`, `method`, `model` |
| `1.89-tree-report` | Summarize a tree, or get the distance between two taxa | `tree` | `format`, `taxon_a`, `taxon_b` |
| `1.89-tree-compare` | Measure how different two trees are (Robinson-Foulds) | `tree_a`, `tree_b` | `rooted` |
| `1.89-protein-properties` | Get weight, pI, charge, stability and hydrophobicity of proteins | `sequences` (protein) | none |
| `1.89-pdb` | Summarize a PDB or mmCIF structure, or get a CA-CA distance | `structure` | `chain`, `residue_a`, `residue_b` |
| `1.89-restriction` | Find restriction sites | `sequences` | `enzymes` (such as `EcoRI,BamHI`) |
| `1.89-motifs` | Get a consensus from motif instances of equal length | `sequences` | none |
| `1.89-entrez-search` | Search PubMed, nucleotide, protein or gene | none | `email`, `database`, `term`, `retmax` |
| `1.89-entrez-fetch` | Download a GenBank or FASTA record | none | `email`, `database`, `accession` |
| `1.89-blast` | Run BLAST at NCBI (first record) | `query` | `email`, `program`, `database`, `max_hits` |

- Inputs are workspace files: find them with `list_files`. Save sequences that
  the user pastes with `write_text_file`, and get public files with
  `download_url`.
- The last three tools need a contact email for NCBI. Ask the user for it; never
  make one up.
- These tools do not cover all of Biopython. Look in `list_tools` for another
  tool first (via-align superposes structures, for example). If there is none,
  say so and offer code to run outside Tonina. Never simulate results.

# Biopython - Computational Molecular Biology in Python

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Biopython is a comprehensive set of freely available Python tools for biological computation: sequence manipulation, file I/O, database access, structural bioinformatics, phylogenetics, and more. Tonina runs it from the `dnalinux/biopython` image, which ships **Biopython 1.89** on **Python 3.13** already installed at `/biopython/bin/python`. There is nothing to `pip install`; invoke that interpreter directly.

## When to Use

Use it for sequences, file formats, NCBI databases, BLAST, pairwise alignment, protein structures, phylogenetic trees, motifs, restriction sites, GenePop files and clustering, and for scripts that combine them.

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
podman run --rm -i -v "$(pwd)":/ftmp -w /ftmp dnalinux/biopython /biopython/bin/python - << 'EOF'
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
podman run --rm -i -v "$(pwd)":/ftmp -w /ftmp dnalinux/biopython /biopython/bin/python - << 'EOF'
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
podman run --rm -i -v "$(pwd)":/ftmp -w /ftmp dnalinux/biopython /biopython/bin/python - << 'EOF'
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
podman run --rm -i -v "$(pwd)":/ftmp -w /ftmp dnalinux/biopython /biopython/bin/python - << 'EOF'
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
podman run --rm -i -v "$(pwd)":/ftmp -w /ftmp dnalinux/biopython /biopython/bin/python - << 'EOF'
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

### 15. Advanced modules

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

**Handle network errors:**
Entrez calls can fail. Wrap them in try/except for `HTTPError` and check identifiers for HTTP 400 responses:

```python
from urllib.error import HTTPError

try:
    handle = Entrez.efetch(db="nucleotide", id=accession)
except HTTPError as e:
    print(f"Error: {e}")
```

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

## Verification

```bash
# Check version (expect 1.89)
podman run --rm dnalinux/biopython /biopython/bin/python -c "import Bio; print(Bio.__version__)"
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

## Additional Resources

- Official documentation: https://biopython.org/docs/latest/
- Tutorial: https://biopython.org/docs/latest/Tutorial/
- Release notes: https://github.com/biopython/biopython/blob/master/NEWS.rst
- Deprecated APIs: https://github.com/biopython/biopython/blob/master/DEPRECATED.rst

## Citation

Cock PJA, Antao T, Chang JT, Chapman BA, Cox CJ, Dalke A, Friedberg I, Hamelryck T, Kauff F, Wilczyński B, de Hoon MJL. Biopython: freely available Python tools for computational molecular biology and bioinformatics. Bioinformatics 25(11): 1422–1423 (2009). https://doi.org/10.1093/bioinformatics/btp163

## Credits

Adapted from the [Biopython skill](https://github.com/K-Dense-AI/scientific-agent-skills/tree/main/skills/biopython) of Scientific Agent Skills. Copyright (c) 2025 K-Dense Inc., used under the MIT License. The full notice is in [LICENSE-K-Dense.txt](LICENSE-K-Dense.txt).
