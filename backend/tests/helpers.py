import gzip
from pathlib import Path

from apps.files.services import register_file
from apps.tool_catalog.models import ToolVersion
from services.paths import workspace_root
from services.podman import ContainerResult


def make_file(workspace, rel: str, content: bytes = b"test\n"):
    host = workspace_root(workspace) / rel
    host.parent.mkdir(parents=True, exist_ok=True)
    host.write_bytes(content)
    return register_file(workspace, rel)


def tool_version(slug: str, version: str) -> ToolVersion:
    return ToolVersion.objects.select_related("tool").get(
        tool__slug=slug, version=version
    )


def files_for_step(step, *, empty: bool = False, adapter: str | None = None) -> dict[str, bytes]:
    adapter = adapter or step.tool_version.adapter
    files: dict[str, bytes] = {}
    for paths in (step.outputs or {}).values():
        for path in paths:
            if empty:
                content = b""
            elif adapter == "fastqc" and path.endswith(".html"):
                content = b"<html><title>FastQC Report</title></html>"
            elif adapter == "fastqc":
                content = b"PK\x03\x04fake-zip"
            elif adapter == "fastp" and path.endswith(".json"):
                content = b'{"summary": {"before_filtering": {}}}'
            elif adapter == "fastp" and path.endswith(".html"):
                content = b"<html>fastp report</html>"
            elif adapter == "fastp" and path.endswith(".gz"):
                content = b"\x1f\x8b\x08\x00fake-gzip"
            elif adapter == "bwa_mem":
                content = (
                    b"@SQ\tSN:ref\tLN:8\n"
                    b"read\t0\tref\t1\t60\t4M\t*\t0\t0\tACGT\tIIII\n"
                )
            elif adapter == "samtools_sort":
                content = b"BAM\x01fake-bam"
            elif adapter == "samtools_index":
                content = b"BAI\x01fake-bai"
            elif adapter.startswith("seurat_"):
                if path.endswith(".rds"):
                    content = b"\x1f\x8b\x08\x00fake-rds"
                elif path.endswith(".png"):
                    content = b"\x89PNG\r\n\x1a\nfake-png"
                elif "sessionInfo" in Path(path).name:
                    content = b"R version 4.5.3 (2026-03-11)\n"
                elif path.endswith("resolution_scan.csv"):
                    content = b"resolution,n_clusters\n0.2,3\n"
                elif path.endswith("cluster_sizes.csv"):
                    content = b"cluster,Freq\n0,10\n"
                elif path.endswith("celltype_evidence.csv"):
                    content = b"assigned,evidence_score,flag\nT,0.1,OK\n"
                elif path.endswith(".csv"):
                    content = b"gene,rank\nG1,1\n"
                else:
                    content = b"gene1\ngene2\n"
            elif adapter.startswith("sra_"):
                if path.endswith(".sra"):
                    content = b"fake-sra-archive"
                else:
                    content = b"@r\nACGT\n+\nIIII\n"
            elif adapter == "geo_download":
                content = gzip.compress(b"geo supplementary data\n")
            elif adapter.startswith("biopython"):
                if adapter == "biopython_stats":
                    content = b'{"files": [], "total_sequences": 1, "total_bases": 4, "mean_length": 4}'
                elif adapter == "biopython_seq_utils":
                    content = b'{"files": [{"name": "x.fasta", "records": []}], "record_count": 1}'
                elif adapter == "biopython_convert":
                    suffix = path.rsplit(".", 1)[-1].lower()
                    content = {
                        "fasta": b">s1\nACGT\n",
                        "fastq": b"@s1\nACGT\n+\nIIII\n",
                        "gb": b"LOCUS       s1 4 bp DNA\n",
                        "embl": b"ID   s1; ; ; DNA;\n",
                        "aln": b"CLUSTAL X (1.81) multiple sequence alignment\n",
                        "phy": b" 2 4\ns1 ACGT\ns2 ACGT\n",
                        "nex": b"#NEXUS\nbegin data;\n",
                    }.get(suffix, b">s1\nACGT\n")
                elif adapter == "biopython_translate":
                    content = b">s1\nMAIV\n"
                elif adapter == "biopython_align":
                    content = (
                        b'{"query_id": "q", "target_id": "t", "mode": "global", '
                        b'"score": 4.0, "alignment": "target 0 ACCGGT 6\\n"}'
                    )
                elif adapter == "biopython_consensus_tree" and path.endswith(".json"):
                    content = b'{"tree_count": 2, "taxa": ["a", "b", "c", "d"]}'
                elif adapter == "biopython_codon_usage":
                    content = b'{"codon_count": 1, "codons": [{"codon": "ATG", "count": 1}]}'
                elif adapter == "biopython_contacts":
                    content = b'{"kind": "chains", "pair_count": 0, "pairs": []}'
                elif adapter in ("biopython_tree", "biopython_consensus_tree"):
                    if path.endswith(".nwk"):
                        content = b"(a:0,b:0.125,c:0.125);\n"
                    else:
                        content = b"  __ a\n |\n_|\n"
                elif adapter == "biopython_tree_report":
                    content = (
                        b'{"format": "newick", "taxon_count": 2, '
                        b'"terminal_taxa": ["a", "b"], "total_branch_length": 1.0, '
                        b'"distance": null}'
                    )
                elif adapter == "biopython_protein_properties":
                    content = (
                        b'{"files": [{"name": "x.fasta", "records": []}], '
                        b'"record_count": 1, "calculated_count": 1}'
                    )
                elif adapter == "biopython_tree_compare":
                    content = (
                        b'{"robinson_foulds": 0, "same_topology": true, '
                        b'"shared_taxa": ["a", "b", "c", "d"]}'
                    )
                elif adapter == "biopython_pdb":
                    content = (
                        b'{"models": 1, "chains": [{"id": "A", "residues": 2, '
                        b'"atoms": 2}], "residue_count": 2, "atom_count": 2, '
                        b'"distance": null}'
                    )
                elif adapter == "biopython_restriction":
                    content = (
                        b'{"enzymes": ["EcoRI"], "files": [{"name": "x.fasta", '
                        b'"records": []}]}'
                    )
                elif adapter == "biopython_motifs":
                    content = (
                        b'{"files": [{"name": "x.fasta", "instances": 3, '
                        b'"consensus": "TATAA", "degenerate_consensus": "TATAA", '
                        b'"counts": {"A": [0.0], "T": [3.0]}}]}'
                    )
                elif adapter == "biopython_entrez_search":
                    content = (
                        b'{"database": "pubmed", "term": "biopython", "count": 2, '
                        b'"retmax": 10, "ids": ["1", "2"]}'
                    )
                elif adapter == "biopython_entrez_fetch":
                    if path.endswith(".gb"):
                        content = b"LOCUS       EU490707 4 bp DNA\n"
                    else:
                        content = b">EU490707\nACGT\n"
                elif adapter == "biopython_blast":
                    content = (
                        b'{"program": "blastn", "database": "nt", "query_id": "q", '
                        b'"query_length": 4, "hit_count": 1, "hits": [{"accession": '
                        b'"EU490707", "title": "t", "length": 4, "evalue": 0.0, '
                        b'"bit_score": 20.0, "score": 20.0, "identities": 4, '
                        b'"align_length": 4}]}'
                    )
                else:
                    content = b"{}"
            elif adapter.startswith("pydock"):
                if adapter == "pydock_blastermaster":
                    if path.endswith("settings.yaml"):
                        content = (
                            b"# The settings these dock files were made with, by "
                            b"blastermaster (ucsf-dock 0.9.0).\n"
                        )
                    elif path.endswith("blastermaster_config.yaml"):
                        content = b"dock_files_generation:\n  receptor_protonation:\n    reduce_options: -HIS\n"
                    else:
                        content = b"fake pyDOCK data\n"
                elif adapter == "pydock_ligand_build":
                    content = gzip.compress(b"fake DB2 ligand library\n")
                elif adapter == "pydock_dock":
                    if path.endswith("scores.csv.gz"):
                        content = gzip.compress(
                            b"name,source,status,rank,total,electrostatic,van_der_waals,"
                            b"polar_desolv,apolar_desolv,lig_lig_vdw,total_strain,max_strain,"
                            b"setnum,matchnum,matched,numscored,seconds\n"
                            b"apap,ligands.db2.gz,ok,1,-24.8,-14.5,-14.8,5.2,-0.7,,0,0,2,547,1012,3092,12.2\n"
                        )
                    elif path.endswith("poses.mol2.gz"):
                        content = gzip.compress(b"@<TRIPOS>MOLECULE\napap\n")
                    else:
                        content = b"# engine=numba poses=True\n"
                elif adapter == "pydock_score":
                    content = (
                        b"name,entry,status,electrostatic,van_der_waals,polar_desolv,"
                        b"apolar_desolv,total\napap,1,ok,-1.0,-2.0,0.5,-0.1,-2.6\n"
                    )
                elif adapter == "pydock_zinc_query":
                    content = (
                        b"s3://zinc3d/zinc-22x/H17/H17P200/a/H17P200-N-xaa.db2.tgz\n"
                    )
                else:
                    content = b"{}"
            elif adapter.startswith("protein_figure"):
                content = (
                    b"\x89PNG\r\n\x1a\n"
                    b"\x00\x00\x00\rIHDR"
                    b"\x00\x00\x06\x40\x00\x00\x06\x40"
                    b"\x08\x02\x00\x00\x00"
                    b"\x00\x00\x00\x00IEND\xaeB`\x82"
                )
            elif adapter.startswith("via_align"):
                if path.endswith(".tsv"):
                    header = [
                        "query",
                        "target",
                        "score",
                        "z",
                        "aligned",
                        "rmsd",
                        "identity",
                        "query_length",
                        "target_length",
                        "query_start",
                        "query_end",
                        "target_start",
                        "target_end",
                        "blocks",
                        "residues",
                    ]
                    if adapter == "via_align_superpose":
                        header += ["fit_pairs", "fit_rmsd", "rotation", "shift"]
                    header += [
                        "query_alignment",
                        "target_alignment",
                        "score_plus_z",
                        "cover",
                    ]
                    values = {
                        "query": "query",
                        "target": "target",
                        "score": "30.5",
                        "z": "20.1",
                        "aligned": "100",
                        "rmsd": "1.00",
                        "identity": "90.0",
                        "query_length": "100",
                        "target_length": "100",
                        "query_start": "1",
                        "query_end": "100",
                        "target_start": "1",
                        "target_end": "100",
                        "blocks": "1-1:100",
                        "residues": "1:1",
                        "fit_pairs": "100",
                        "fit_rmsd": "1.00",
                        "rotation": "1,0,0,0,1,0,0,0,1",
                        "shift": "0,0,0",
                        "query_alignment": "ACGT",
                        "target_alignment": "ACGT",
                        "score_plus_z": "50.6",
                        "cover": "100.0",
                    }
                    content = (
                        "\t".join(header)
                        + "\n"
                        + "\t".join(values[name] for name in header)
                        + "\n"
                    ).encode()
                else:
                    content = (
                        b"REMARK   1 CHAIN A: query\n"
                        b"REMARK   1 CHAIN B: target\n"
                        b"ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00           C\n"
                        b"ATOM      2  CA  ALA B   1       1.000   0.000   0.000  1.00  0.00           C\n"
                    )
            else:
                content = b"index-data"
            files[path] = content
    return files


class FakePodmanClient:
    def __init__(
        self,
        *,
        files: dict[str, bytes] | None = None,
        exit_code: int = 0,
        timed_out: bool = False,
        digests: dict[str, str] | None = None,
        digest: str | None = None,
        check_exit: int = 0,
        inspect_state: dict | None = None,
        log_lines: list[str] | None = None,
    ):
        self.files = files or {}
        self.exit_code = exit_code
        self.timed_out = timed_out
        self.digests = digests or {}
        self.digest = digest
        self.check_exit = check_exit
        self.inspect_state = inspect_state
        self.log_lines = log_lines or []
        self.removed: list[str] = []
        self.stopped: list[str] = []
        self.runs: list[dict] = []

    def image_exists(self, ref: str) -> bool:
        return True

    def pull(self, ref: str) -> dict:
        return {}

    def verify_architecture(self, ref: str) -> str:
        return "arm64"

    def resolve_digests(self, ref: str) -> list[str]:
        return [self.digests.get(ref) or self.digest or "sha256:unknown"]

    def resolve_digest(self, ref: str) -> str:
        return self.resolve_digests(ref)[0]

    def run_container(self, **kwargs) -> ContainerResult:
        self.runs.append(kwargs)
        name = kwargs["name"]
        host_workspace = Path(kwargs["host_workspace"])
        if self.exit_code == 0 and not self.timed_out:
            for rel, content in self.files.items():
                target = host_workspace / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
        on_log = kwargs.get("on_log")
        if on_log:
            for line in self.log_lines:
                on_log(line)
        return ContainerResult(
            exit_code=self.exit_code,
            container_name=name,
            log="\n".join(self.log_lines),
            timed_out=self.timed_out,
        )

    def run_check(self, **kwargs):
        return self.check_exit, "validation output"

    def inspect_container(self, name: str):
        return self.inspect_state

    def stop(self, name: str) -> None:
        self.stopped.append(name)

    def remove(self, name: str) -> None:
        self.removed.append(name)
