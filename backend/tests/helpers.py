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

    def build_run_command(self, **kwargs) -> list[str]:
        return [
            "podman",
            "run",
            "--name",
            kwargs["name"],
            kwargs["image"],
            *kwargs["argv"],
        ]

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
