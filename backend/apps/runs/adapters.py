"""Tool adapters: argv construction, output paths, and output validation.

The catalog owns the contract (slots, output groups, parameter schema). This
module is the server-side implementation of that contract: it maps canonical
parameter names to argv, computes result paths inside ``results/``, and checks
the declared outputs. No shell strings are used.
"""
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from services.errors import InvalidPath, PathNotFound
from services.paths import display_name, join_relative, resolve_workspace_path


class AdapterError(Exception):
    pass


@dataclass
class CommandSpec:
    argv: list[str]
    stdout_rel: str | None = None


@dataclass
class AdapterContext:
    workspace: object
    parameters: dict
    inputs: dict[str, list[str]]
    outputs: dict[str, list[str]]


def _container(rel: str) -> str:
    return f"/workspace/{rel}"


def _values(inputs: dict, slot: str) -> list[str]:
    return [path for path in (inputs.get(slot) or []) if path]


def _one(inputs: dict, slot: str) -> str:
    values = _values(inputs, slot)
    if len(values) != 1:
        raise AdapterError(f"Slot {slot!r} must resolve to exactly one path.")
    return values[0]


def _stem(path: str) -> str:
    name = display_name(path)
    for suffix in (".gz", ".bz2", ".xz"):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
    for suffix in (".fastq", ".fq", ".fasta", ".fa", ".fna", ".bam", ".sam"):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name or "sample"


def _result(*parts: str) -> str:
    return join_relative("results", *parts)


def _threads(parameters: dict, default: int = 1) -> int:
    return int(parameters.get("threads", default))


# --- output computation ---------------------------------------------------


def compute_outputs(adapter: str, parameters: dict, inputs: dict[str, list[str]]) -> dict[str, list[str]]:
    if adapter == "fastqc":
        reads = _values(inputs, "reads")
        if not reads:
            raise AdapterError("FastQC requires at least one read file.")
        html = [_result("fastqc", f"{_stem(path)}_fastqc.html") for path in reads]
        data = [_result("fastqc", f"{_stem(path)}_fastqc.zip") for path in reads]
        return {"qc_reports": html, "qc_data": data}

    if adapter == "fastp":
        read_1 = _one(inputs, "reads_1")
        read_2 = _one(inputs, "reads_2")
        return {
            "read_1_out": [_result("fastp", f"{_stem(read_1)}.clean.fq.gz")],
            "read_2_out": [_result("fastp", f"{_stem(read_2)}.clean.fq.gz")],
            "report": [_result("fastp", "fastp.json")],
            "html_report": [_result("fastp", "fastp.html")],
        }

    if adapter == "bwa_index":
        reference = _one(inputs, "reference")
        copied = _result("bwa_index", display_name(reference))
        suffixes = ("", ".amb", ".ann", ".bwt", ".pac", ".sa")
        return {"bwa_index": [copied + suffix for suffix in suffixes]}

    if adapter == "bwa_mem":
        read_1 = _one(inputs, "reads_1")
        paired = bool(parameters.get("paired", True))
        if paired:
            _one(inputs, "reads_2")
        return {"alignment_sam": [_result("align", f"{_stem(read_1)}.sam")]}

    if adapter == "samtools_sort":
        alignment = _one(inputs, "alignment")
        return {"sorted_bam": [_result("align", f"{_stem(alignment)}.sorted.bam")]}

    if adapter == "samtools_index":
        bam = _one(inputs, "bam")
        return {"bam_index": [f"{bam}.bai"]}

    if adapter == "biopython_stats":
        if not _values(inputs, "sequences"):
            raise AdapterError("Biopython requires at least one sequence file.")
        return {"statistics": [_result("biopython", "sequence_stats.json")]}

    if adapter == "spades":
        _one(inputs, "reads_1")
        _one(inputs, "reads_2")
        return {
            "contigs": [_result("spades", "contigs.fasta")],
            "scaffolds": [_result("spades", "scaffolds.fasta")],
        }

    raise AdapterError(f"No output contract for adapter {adapter!r}.")


# --- host preparation -----------------------------------------------------


def prepare(adapter: str, context: AdapterContext) -> None:
    """Host-side preparation before the container runs."""
    if adapter == "bwa_index":
        reference = _one(context.inputs, "reference")
        copied = context.outputs["bwa_index"][0]
        _, source = resolve_workspace_path(
            context.workspace, reference, allow_empty=False, must_exist=True
        )
        _, target = resolve_workspace_path(context.workspace, copied, allow_empty=False)
        target.parent.mkdir(parents=True, exist_ok=True)
        for suffix in ("", ".amb", ".ann", ".bwt", ".pac", ".sa"):
            candidate = target.with_name(target.name + suffix)
            if candidate.exists():
                candidate.unlink()
        shutil.copyfile(source, target)


# --- argv -----------------------------------------------------------------


def build_command(
    adapter: str, parameters: dict, inputs: dict[str, list[str]], outputs: dict[str, list[str]]
) -> CommandSpec:
    if adapter == "fastqc":
        reads = _values(inputs, "reads")
        argv = [
            "fastqc",
            "--outdir",
            "/workspace/results/fastqc",
            "-t",
            str(_threads(parameters)),
            *[_container(path) for path in reads],
        ]
        return CommandSpec(argv)

    if adapter == "fastp":
        read_1 = _one(inputs, "reads_1")
        read_2 = _one(inputs, "reads_2")
        out_1 = outputs["read_1_out"][0]
        out_2 = outputs["read_2_out"][0]
        report = outputs["report"][0]
        html = outputs["html_report"][0]
        argv = [
            "/opt/miniconda3/bin/fastp",
            "-i",
            _container(read_1),
            "-I",
            _container(read_2),
            "-o",
            _container(out_1),
            "-O",
            _container(out_2),
            "-j",
            _container(report),
            "-h",
            _container(html),
            "--qualified_quality_phred",
            str(int(parameters.get("qualified_quality_phred", 20))),
            "--length_required",
            str(int(parameters.get("length_required", 30))),
            "-w",
            str(_threads(parameters)),
        ]
        return CommandSpec(argv)

    if adapter == "bwa_index":
        copied = outputs["bwa_index"][0]
        return CommandSpec(["bwa", "index", _container(copied)])

    if adapter == "bwa_mem":
        prefix = _index_prefix(inputs.get("bwa_index") or [])
        if prefix is None:
            prefix = _one(inputs, "reference")
        read_1 = _one(inputs, "reads_1")
        argv = [
            "bwa",
            "mem",
            "-t",
            str(_threads(parameters)),
            _container(prefix),
            _container(read_1),
        ]
        if bool(parameters.get("paired", True)):
            argv.append(_container(_one(inputs, "reads_2")))
        return CommandSpec(argv, stdout_rel=outputs["alignment_sam"][0])

    if adapter == "samtools_sort":
        alignment = _one(inputs, "alignment")
        out = outputs["sorted_bam"][0]
        return CommandSpec(
            [
                "samtools",
                "sort",
                "-@",
                str(_threads(parameters)),
                "-o",
                _container(out),
                _container(alignment),
            ]
        )

    if adapter == "samtools_index":
        bam = _one(inputs, "bam")
        return CommandSpec(["samtools", "index", _container(bam)])

    if adapter == "biopython_stats":
        sequences = _values(inputs, "sequences")
        return CommandSpec(
            ["/biopython/bin/python", "-c", BIOPYTHON_STATS_SCRIPT]
            + [_container(path) for path in sequences],
            stdout_rel=outputs["statistics"][0],
        )

    if adapter == "spades":
        read_1 = _one(inputs, "reads_1")
        read_2 = _one(inputs, "reads_2")
        return CommandSpec(
            [
                "spades.py",
                "-1",
                _container(read_1),
                "-2",
                _container(read_2),
                "-o",
                "/workspace/results/spades",
                "-t",
                str(_threads(parameters, default=2)),
                "-m",
                str(int(parameters.get("memory_gb", 8))),
                "--only-assembler",
            ]
        )

    raise AdapterError(f"No command contract for adapter {adapter!r}.")


BIOPYTHON_STATS_SCRIPT = r"""
import gzip
import json
import os
import sys
from Bio import SeqIO

files = []
total_sequences = 0
total_bases = 0
for path in sys.argv[1:]:
    fmt = "fastq" if path.endswith((".fastq", ".fq", ".fastq.gz", ".fq.gz")) else "fasta"
    opener = gzip.open if path.endswith(".gz") else open
    count = 0
    bases = 0
    shortest = None
    longest = 0
    with opener(path, "rt") as handle:
        for record in SeqIO.parse(handle, fmt):
            length = len(record.seq)
            count += 1
            bases += length
            shortest = length if shortest is None else min(shortest, length)
            longest = max(longest, length)
    files.append({
        "name": os.path.basename(path),
        "format": fmt,
        "sequences": count,
        "bases": bases,
        "min_length": shortest,
        "max_length": longest,
    })
    total_sequences += count
    total_bases += bases

print(json.dumps({
    "files": files,
    "total_sequences": total_sequences,
    "total_bases": total_bases,
    "mean_length": (total_bases / total_sequences) if total_sequences else 0,
}, indent=2))
"""


_INDEX_SUFFIXES = (".amb", ".ann", ".bwt", ".pac", ".sa")


def _index_prefix(paths: list[str]) -> str | None:
    for path in paths:
        if not any(path.endswith(suffix) for suffix in _INDEX_SUFFIXES):
            return path
    return None


# --- validation -----------------------------------------------------------


def _host_exists(workspace, rel: str) -> tuple[Path, int]:
    _, host = resolve_workspace_path(workspace, rel, allow_empty=False, must_exist=True)
    return host, host.stat().st_size


def validate_outputs(
    adapter: str,
    workspace,
    outputs: dict[str, list[str]],
    *,
    container_check=None,
) -> list[dict]:
    checks: list[dict] = []

    def add(name: str, ok: bool, message: str = ""):
        checks.append({"check": name, "ok": ok, "message": message})

    for group, paths in outputs.items():
        if not paths:
            add(f"{group}:present", False, "No paths were declared for this output group.")
            continue
        for rel in paths:
            try:
                host, size = _host_exists(workspace, rel)
            except (PathNotFound, InvalidPath) as exc:
                add(f"{group}:{rel}", False, str(exc))
                continue
            add(f"{group}:{rel}:non_empty", size > 0, f"{size} bytes")
            if size == 0:
                continue

            if adapter == "fastqc" and rel.endswith(".html"):
                text = host.read_text(encoding="utf-8", errors="replace")[:200000]
                add(
                    f"{group}:{rel}:fastqc_marker",
                    "FastQC" in text,
                    "HTML report contains the FastQC marker." if "FastQC" in text else "Missing FastQC marker.",
                )
            elif adapter == "fastp" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    add(
                        f"{group}:{rel}:json",
                        "summary" in report,
                        "fastp JSON contains a summary." if "summary" in report else "Missing summary.",
                    )
            elif adapter == "fastp" and rel.endswith(".gz"):
                with open(host, "rb") as handle:
                    magic = handle.read(2)
                add(
                    f"{group}:{rel}:gzip",
                    magic == b"\x1f\x8b",
                    "gzip magic bytes present." if magic == b"\x1f\x8b" else "Not a gzip file.",
                )
            elif adapter == "bwa_mem" and rel.endswith(".sam"):
                with open(host, "r", encoding="utf-8", errors="replace") as handle:
                    head = [handle.readline() for _ in range(5)]
                add(
                    f"{group}:{rel}:sam_header",
                    head[0].startswith("@") and any(line.startswith("@SQ") for line in head),
                    "SAM header with @SQ present.",
                )
                add(
                    f"{group}:{rel}:sam_records",
                    any(line.strip() and not line.startswith("@") for line in head),
                    "At least one alignment record is present.",
                )
            elif adapter == "samtools_sort" and rel.endswith(".bam"):
                with open(host, "rb") as handle:
                    magic = handle.read(4)
                is_bam = magic == b"BAM\x01" or magic[:2] == b"\x1f\x8b"
                add(
                    f"{group}:{rel}:bam_magic",
                    is_bam,
                    "BAM/BGZF magic present." if is_bam else "Not a BAM file.",
                )
                if container_check is not None:
                    exit_code, output = container_check(
                        ["samtools", "quickcheck", "-v", _container(rel)]
                    )
                    add(
                        f"{group}:{rel}:samtools_quickcheck",
                        exit_code == 0,
                        output.strip()[:500] or f"exit {exit_code}",
                    )
            elif adapter == "samtools_index" and rel.endswith(".bai"):
                with open(host, "rb") as handle:
                    magic = handle.read(4)
                add(
                    f"{group}:{rel}:bai_magic",
                    magic == b"BAI\x01",
                    "BAI magic present." if magic == b"BAI\x01" else "Not a BAI file.",
                )
            elif adapter == "biopython_stats" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    ok = (
                        isinstance(report.get("files"), list)
                        and isinstance(report.get("total_sequences"), int)
                        and report["total_sequences"] > 0
                    )
                    add(
                        f"{group}:{rel}:statistics",
                        ok,
                        "Sequence statistics present."
                        if ok
                        else "Missing files/total_sequences or no sequences parsed.",
                    )
            elif adapter == "spades" and rel.endswith(".fasta"):
                with open(host, "r", encoding="utf-8", errors="replace") as handle:
                    first = handle.readline().strip()
                add(
                    f"{group}:{rel}:fasta",
                    first.startswith(">"),
                    "FASTA header present." if first.startswith(">") else "No FASTA header.",
                )

    return checks


def validation_ok(checks: list[dict]) -> bool:
    return all(check["ok"] for check in checks)
