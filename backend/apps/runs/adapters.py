"""Tool adapters: argv construction, output paths, and output validation.

The catalog owns the contract (slots, output groups, parameter schema). This
module is the server-side implementation of that contract: it maps canonical
parameter names to argv, computes result paths (normally under ``results/``;
Seurat and SRA use ``data/``), and checks the declared outputs. No shell
strings are used.
"""
import csv
import gzip
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

from services.errors import InvalidPath, PathNotFound
from services.paths import (
    display_name,
    join_relative,
    normalize_relative_path,
    resolve_workspace_path,
)


class AdapterError(Exception):
    pass


@dataclass
class CommandSpec:
    argv: list[str]
    stdout_rel: str | None = None
    mount_point: str = "/workspace"
    mount_subdir: str = ""
    env: dict[str, str] = field(default_factory=dict)


@dataclass
class AdapterContext:
    workspace: object
    parameters: dict
    inputs: dict[str, list[str]]
    outputs: dict[str, list[str]]


# Seurat skill scripts hard-code their data root as /data. All declared inputs
# and outputs for these adapters are workspace-relative paths under data/.
_SEURAT_SCRIPTS = {
    "seurat_load_qc": "actions_1_to_3.R",
    "seurat_normalize_hvg": "actions_4_to_5.R",
    "seurat_hvg_report": "action_5_hvg_report.R",
    "seurat_integrate_rpca": "action_6_7_integrate.R",
    "seurat_cluster": "action_8_9_cluster.R",
    "seurat_annotate": "action_10_annotate.R",
}
_SRA_ADAPTERS = {"sra_prefetch", "sra_fasterq_paired", "sra_fasterq_single"}
_GEO_ADAPTER = "geo_download"
_VIA_ADAPTERS = {
    "via_align",
    "via_align_superpose",
    "via_align_search",
    "via_align_all_vs_all",
}
_VIA_STRUCTURE_RE = re.compile(r"\.(?:pdb|ent|cif|mmcif)(?:\.gz)?$", re.IGNORECASE)
_VIA_CHAIN_RE = re.compile(r"^[A-Za-z0-9]{1,4}$")
_VIA_TSV_COLUMNS = {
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
    "query_alignment",
    "target_alignment",
    "score_plus_z",
    "cover",
}
_VIA_SUPERPOSE_COLUMNS = {"fit_pairs", "fit_rmsd", "rotation", "shift"}
_VIA_AMINO_ACIDS = {
    "ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS", "ILE",
    "LEU", "LYS", "MET", "MSE", "PHE", "PRO", "PYL", "SEC", "SER", "THR",
    "TRP", "TYR", "VAL",
}
_CIF_TOKEN_RE = re.compile(r"""'[^']*'|"[^"]*"|\S+""")
_ACCESSION_RE = re.compile(r"^(SRR|ERR|DRR)[0-9]{5,12}$")
_GSM_RE = re.compile(r"^GSM[0-9]{4,9}$")
_GEO_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*\.gz$")
_CONDITION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_GEO_MAX_LISTING_BYTES = 4 * 1024 * 1024


def mount_point(adapter: str) -> str:
    return "/data" if adapter in _SEURAT_SCRIPTS else "/workspace"


def mount_subdir(adapter: str) -> str:
    # Seurat's reviewed scripts use /data as the root of the workspace data dir.
    return "data" if adapter in _SEURAT_SCRIPTS else ""


def output_roots(adapter: str) -> tuple[str, ...]:
    if adapter in _SEURAT_SCRIPTS or adapter in _SRA_ADAPTERS or adapter == _GEO_ADAPTER:
        return ("data",)
    return ("results",)


def _container(rel: str, mount: str = "/workspace") -> str:
    return f"{mount}/{rel}"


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


def _data(*parts: str) -> str:
    return join_relative("data", *parts)


def _threads(parameters: dict, default: int = 1) -> int:
    return int(parameters.get("threads", default))


def _accession(parameters: dict) -> str:
    accession = str(parameters.get("accession", "")).strip().upper()
    if not _ACCESSION_RE.fullmatch(accession):
        raise AdapterError("accession must look like SRR123456, ERR123456, or DRR123456.")
    return accession


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            for key, value in attrs:
                if key.lower() == "href" and value:
                    self.hrefs.append(value)


def _geo_accession(parameters: dict) -> str:
    accession = str(parameters.get("accession", "")).strip().upper()
    if not _GSM_RE.fullmatch(accession):
        raise AdapterError("accession must be a GEO sample accession such as GSM5821748.")
    return accession


def _geo_suppl_url(accession: str) -> str:
    directory = accession[:-3] + "nnn"
    return f"https://ftp.ncbi.nlm.nih.gov/geo/samples/{directory}/{accession}/suppl/"


def _geo_list_files(accession: str) -> list[str]:
    """List the .gz supplementary files for a GSM from NCBI's directory index."""
    url = _geo_suppl_url(accession)
    request = Request(url, headers={"User-Agent": "DNALinux/1.0"})
    try:
        with urlopen(request, timeout=20) as response:
            status = getattr(response, "status", 200)
            final = urlsplit(response.geturl())
            if status != 200:
                raise AdapterError(f"GEO returned HTTP {status} for {accession}.")
            if final.scheme != "https" or final.hostname != "ftp.ncbi.nlm.nih.gov":
                raise AdapterError("GEO listing redirected outside ftp.ncbi.nlm.nih.gov.")
            body = response.read(_GEO_MAX_LISTING_BYTES + 1)
    except AdapterError:
        raise
    except Exception as exc:  # noqa: BLE001 - network errors have many types
        raise AdapterError(
            f"Could not list GEO supplementary files for {accession}: {exc}"
        ) from exc
    if len(body) > _GEO_MAX_LISTING_BYTES:
        raise AdapterError("GEO directory listing is unexpectedly large.")
    parser = _LinkParser()
    parser.feed(body.decode("utf-8", errors="replace"))
    names: set[str] = set()
    for href in parser.hrefs:
        parsed = urlsplit(href)
        if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
            continue
        name = unquote(parsed.path)
        if "/" in name or not _GEO_FILE_RE.fullmatch(name):
            continue
        names.add(name)
    if not names:
        raise AdapterError(
            f"No safe .gz supplementary files were found for {accession}; "
            "the sample may not have processed data."
        )
    return sorted(names)


def _via_structure_ext(rel: str) -> str:
    name = display_name(rel)
    match = _VIA_STRUCTURE_RE.search(name)
    if not match:
        raise AdapterError(
            f"Structure file {name!r} must be PDB or mmCIF "
            "(.pdb, .ent, .cif, .mmcif), optionally .gz."
        )
    return match.group(0).lower()


def _via_output_stem(rel: str) -> str:
    name = display_name(rel)
    if name.lower().endswith(".gz"):
        name = name[:-3]
    lower = name.lower()
    for suffix in (".mmcif", ".pdb", ".ent", ".cif"):
        if lower.endswith(suffix):
            name = name[: -len(suffix)]
            break
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._-")
    return (safe or "structure")[:80]


def _via_staged_names(paths: list[str]) -> list[str]:
    """Sanitized, collision-free staged filenames preserving structure extensions."""
    used: set[str] = set()
    names: list[str] = []
    for path in paths:
        ext = _via_structure_ext(path)
        stem = _via_output_stem(path)
        name = f"{stem}{ext}"
        counter = 2
        while name in used:
            name = f"{stem}_{counter}{ext}"
            counter += 1
        used.add(name)
        names.append(name)
    return names


def _via_chain(chain, key: str) -> str | None:
    if chain is None:
        return None
    value = str(chain).strip()
    if not value:
        return None
    if not _VIA_CHAIN_RE.fullmatch(value):
        raise AdapterError(f"{key} must be a 1-4 character alphanumeric chain identifier.")
    return value


def _via_with_chain(path: str, chain: str | None) -> str:
    return f"{path}:{chain}" if chain else path


def _via_cif_token(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in {"'", '"'}:
        return token[1:-1]
    return token


def _via_chains_from_pdb(handle) -> list[str] | None:
    chains: list[str] = []
    model = 1
    for line in handle:
        if line.startswith("MODEL"):
            if chains:
                break
            try:
                model = int(line[5:].strip() or "1")
            except ValueError:
                model = 1
            continue
        if line.startswith("ENDMDL"):
            if chains:
                break
            continue
        if model != 1 or not line.startswith(("ATOM", "HETATM")):
            continue
        if len(line) < 22:
            continue
        residue = line[17:20].strip().upper()
        atom = line[12:16].strip()
        if residue not in _VIA_AMINO_ACIDS or atom != "CA":
            continue
        chain = line[21].strip()
        if chain and not _VIA_CHAIN_RE.fullmatch(chain):
            return None
        if chain not in chains:
            chains.append(chain)
    return chains


def _via_chains_from_cif(handle) -> list[str] | None:
    chains: list[str] = []
    tags: list[str] = []
    collecting_tags = False
    columns: dict[str, int] | None = None
    token_buffer: list[str] = []
    width = 0
    for raw in handle:
        line = raw.strip()
        if columns is None:
            if line == "loop_":
                tags = []
                collecting_tags = True
                continue
            if collecting_tags:
                if line.startswith("_"):
                    tags.append(line)
                    continue
                collecting_tags = False
                if not tags or not tags[0].startswith("_atom_site."):
                    tags = []
                    continue
                columns = {
                    tag.split(".", 1)[1].strip(): index
                    for index, tag in enumerate(tags)
                }
                width = len(tags)
                token_buffer = []
                if not line:
                    continue
            else:
                continue

        if not line or line.startswith("#"):
            if line.startswith("#"):
                break
            continue
        if line == "loop_" or line.startswith(("data_", "_")):
            break

        token_buffer.extend(_via_cif_token(token) for token in _CIF_TOKEN_RE.findall(line))
        while len(token_buffer) >= width:
            row = token_buffer[:width]
            del token_buffer[:width]
            model_index = columns.get("pdbx_PDB_model_num")
            if model_index is not None and row[model_index].strip() not in {"1", "?", "."}:
                continue
            res_index = columns.get("auth_comp_id", columns.get("label_comp_id"))
            atom_index = columns.get("auth_atom_id", columns.get("label_atom_id"))
            chain_index = columns.get("auth_asym_id", columns.get("label_asym_id"))
            if res_index is None or atom_index is None or chain_index is None:
                return None
            if row[atom_index].strip() != "CA":
                continue
            if row[res_index].strip().upper() not in _VIA_AMINO_ACIDS:
                continue
            chain = row[chain_index].strip()
            if chain in {".", "?"}:
                chain = ""
            if chain and not _VIA_CHAIN_RE.fullmatch(chain):
                return None
            if chain not in chains:
                chains.append(chain)
    return chains


def _via_structure_chains(workspace, rel: str) -> list[str] | None:
    name = display_name(rel).lower()
    if name.endswith(".gz"):
        name = name[:-3]
    is_cif = name.endswith((".cif", ".mmcif"))
    is_pdb = name.endswith((".pdb", ".ent"))
    if not (is_cif or is_pdb):
        return None
    try:
        _, host = resolve_workspace_path(
            workspace, rel, allow_empty=False, must_exist=True
        )
        opener = (
            gzip.open
            if display_name(rel).lower().endswith(".gz")
            else open
        )
        with opener(host, "rt", encoding="utf-8", errors="replace") as handle:
            if is_cif:
                return _via_chains_from_cif(handle)
            return _via_chains_from_pdb(handle)
    except (OSError, UnicodeError, PathNotFound, InvalidPath):
        return None


def _via_chain_for_structure(
    workspace, rel: str, chain, key: str
) -> str | None:
    explicit = _via_chain(chain, key)
    if explicit:
        return explicit
    if workspace is None:
        return None
    chains = _via_structure_chains(workspace, rel)
    if chains is None or not chains:
        return None
    if len(chains) > 1:
        labels = ", ".join(chain or "(blank)" for chain in chains)
        raise AdapterError(
            f"Structure {display_name(rel)!r} contains multiple protein chains "
            f"({labels}); set {key} to select one chain."
        )
    return chains[0] or None


def _via_kind_args(parameters: dict) -> list[str]:
    args: list[str] = []
    for key, flag in (
        ("input_kind", "--input-kind"),
        ("query_kind", "--query-kind"),
        ("target_kind", "--target-kind"),
    ):
        value = str(parameters.get(key) or "auto").strip()
        if value not in {"auto", "predicted", "solved"}:
            raise AdapterError(f"{key} must be auto, predicted, or solved.")
        if value != "auto":
            args.extend([flag, value])
    return args


def _via_hit_args(parameters: dict, *, allow_exhaustive: bool) -> list[str]:
    args: list[str] = []
    exhaustive = bool(parameters.get("exhaustive", False))
    if exhaustive and not allow_exhaustive:
        raise AdapterError("exhaustive is not available for this operation.")
    if exhaustive:
        if "min_score" in parameters:
            raise AdapterError("exhaustive cannot be combined with min_score.")
        sort = str(parameters.get("sort") or "both")
        if sort != "both":
            raise AdapterError(
                "exhaustive ranks hits by Z; leave sort at 'both' or omit it."
            )
        args.append("--exhaustive")
    min_z = str(parameters.get("min_z", "4")).strip()
    if min_z != "off" and not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", min_z):
        raise AdapterError("min_z must be a non-negative number or 'off'.")
    args.extend(["--min-z", min_z])
    if not exhaustive and parameters.get("min_score") is not None:
        args.extend(["--min-score", str(parameters["min_score"])])
    if parameters.get("max_hits") is not None:
        args.extend(["--max-hits", str(int(parameters["max_hits"]))])
    if not exhaustive:
        args.extend(["--sort", str(parameters.get("sort") or "both")])
    args.extend(["--adjust", str(parameters.get("adjust") or "on")])
    args.extend(["--threads", str(_threads(parameters))])
    return args


def _via_stage_dir(adapter: str) -> str:
    if adapter in {"via_align", "via_align_superpose"}:
        return _result("via_align", "staging", "pair")
    if adapter == "via_align_search":
        return _result("via_align", "staging", "search")
    if adapter == "via_align_all_vs_all":
        return _result("via_align", "staging", "all_vs_all")
    raise AdapterError(f"No via-align staging directory for adapter {adapter!r}.")


def _via_search_targets_dir() -> str:
    return _result("via_align", "staging", "search_targets")


def _via_stage_files(context: AdapterContext, rel_dir: str, files: list[tuple[str, str]]) -> None:
    _, host_dir = resolve_workspace_path(
        context.workspace, rel_dir, allow_empty=False
    )
    if host_dir.exists():
        shutil.rmtree(host_dir)
    host_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(host_dir, 0o777)
    except OSError:
        pass
    for source_rel, filename in files:
        _, source = resolve_workspace_path(
            context.workspace, source_rel, allow_empty=False, must_exist=True
        )
        target = host_dir / filename
        shutil.copyfile(source, target)
        try:
            os.chmod(target, 0o644)
        except OSError:
            pass


def _via_validate_inputs(inputs: dict, slot: str, *, single: bool) -> list[str]:
    paths = _values(inputs, slot)
    if not paths:
        raise AdapterError(f"Slot {slot!r} requires at least one structure file.")
    if single and len(paths) != 1:
        raise AdapterError(f"Slot {slot!r} must resolve to exactly one path.")
    for path in paths:
        _via_structure_ext(path)
    return paths


def _read_tsv(workspace, rel: str) -> list[dict]:
    if workspace is None:
        raise AdapterError("A workspace is required to read a TSV manifest.")
    try:
        _, host = resolve_workspace_path(
            workspace, rel, allow_empty=False, must_exist=True
        )
        with host.open("r", encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle, delimiter="\t"))
    except (PathNotFound, InvalidPath) as exc:
        raise AdapterError(str(exc)) from exc
    except (OSError, UnicodeError, csv.Error) as exc:
        raise AdapterError(f"Could not read {rel!r}: {exc}") from exc


def _conditions(workspace, manifest_rel: str, *, require_matrix: bool = False) -> list[str]:
    rows = _read_tsv(workspace, manifest_rel)
    required = {"condition"}
    if require_matrix:
        required |= {"features", "barcodes", "matrix"}
    if not rows:
        raise AdapterError("The samples manifest has no data rows.")
    missing = required - set(rows[0])
    if missing:
        raise AdapterError(
            f"The samples manifest is missing columns: {', '.join(sorted(missing))}."
        )
    conditions: list[str] = []
    seen: set[str] = set()
    for row in rows:
        condition = str(row.get("condition") or "").strip()
        if not _CONDITION_RE.fullmatch(condition):
            raise AdapterError(
                f"Unsafe or empty condition name {condition!r}; use letters, digits, dot, dash, underscore."
            )
        if condition in seen:
            raise AdapterError(f"Duplicate condition {condition!r} in the manifest.")
        seen.add(condition)
        conditions.append(condition)
    if require_matrix:
        for row in rows:
            for column in ("features", "barcodes", "matrix"):
                name = str(row.get(column) or "").strip()
                if not name:
                    raise AdapterError(f"Manifest row {row.get('condition')!r} lacks {column}.")
                try:
                    normalize_relative_path(f"data/{name}", allow_empty=False)
                except Exception as exc:  # noqa: BLE001
                    raise AdapterError(f"Unsafe manifest path {name!r}.") from exc
    return conditions


def _manifest_input_paths(workspace, manifest_rel: str) -> set[str]:
    rows = _read_tsv(workspace, manifest_rel)
    paths: set[str] = set()
    for row in rows:
        for column in ("features", "barcodes", "matrix"):
            name = str(row.get(column) or "").strip()
            if name:
                try:
                    paths.add(
                        normalize_relative_path(f"data/{name}", allow_empty=False)
                    )
                except Exception as exc:  # noqa: BLE001
                    raise AdapterError(f"Unsafe manifest path {name!r}.") from exc
    return paths


def _require_inputs(inputs: dict, slot: str, expected: list[str]) -> None:
    missing = set(expected) - set(_values(inputs, slot))
    if missing:
        raise AdapterError(
            f"Slot {slot!r} must use the workflow's canonical paths; missing: "
            + ", ".join(sorted(missing))
        )


def _seurat_env(adapter: str, parameters: dict) -> dict[str, str]:
    if adapter == "seurat_load_qc":
        return {
            "MIN_CELLS": str(int(parameters.get("min_cells", 3))),
            "MIN_FEAT": str(int(parameters.get("min_feat", 500))),
            "QC_MIN_GENES": str(int(parameters.get("qc_min_genes", 500))),
            "QC_MAX_GENES": str(int(parameters.get("qc_max_genes", 5000))),
            "QC_MAX_MITO": str(float(parameters.get("qc_max_mito", 10))),
            "MT_PATTERN": str(parameters.get("mt_pattern", "^MT-")),
        }
    if adapter == "seurat_normalize_hvg":
        return {
            "NORM_METHOD": str(parameters.get("norm_method", "LogNormalize")),
            "SCALE_FACTOR": str(float(parameters.get("scale_factor", 10000))),
            "HVG_METHOD": str(parameters.get("hvg_method", "vst")),
            "NFEATURES": str(int(parameters.get("nfeatures", 1100))),
        }
    if adapter == "seurat_hvg_report":
        return {
            "TOP_N_LABELS": str(int(parameters.get("top_n_labels", 10))),
            "PLOT_DPI": str(int(parameters.get("plot_dpi", 150))),
        }
    if adapter == "seurat_integrate_rpca":
        return {
            "NFEATURES_INT": str(int(parameters.get("nfeatures_int", 2000))),
            "NPCS": str(int(parameters.get("npcs", 50))),
            "RPCA_DIMS": str(parameters.get("rpca_dims", "1:30")),
            "K_ANCHOR": str(int(parameters.get("k_anchor", 5))),
            "RUN_INTEGRATION": "yes",
        }
    if adapter == "seurat_cluster":
        return {
            "NPCS": str(int(parameters.get("npcs", 50))),
            "CLUSTER_DIMS": str(parameters.get("cluster_dims", "1:35")),
            "TSNE_DIMS": str(parameters.get("tsne_dims", "1:35")),
            "RES_GRID": str(parameters.get("res_grid", "0.2,0.3,0.4,0.6,0.8,1.0")),
            "TARGET_CLUSTERS": str(int(parameters.get("target_clusters", 13))),
            "TSNE_PERPLEXITY": str(float(parameters.get("tsne_perplexity", 30))),
        }
    if adapter == "seurat_annotate":
        return {
            "MIN_MARKERS": str(int(parameters.get("min_markers", 2))),
            "NBIN": str(int(parameters.get("nbin", 24))),
            "SCORE_SEED": str(int(parameters.get("score_seed", 1))),
        }
    raise AdapterError(f"No Seurat environment contract for adapter {adapter!r}.")


# --- output computation ---------------------------------------------------


def compute_outputs(
    adapter: str,
    parameters: dict,
    inputs: dict[str, list[str]],
    workspace=None,
) -> dict[str, list[str]]:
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

    if adapter in {"via_align", "via_align_superpose"}:
        query = _via_validate_inputs(inputs, "query", single=True)[0]
        target = _via_validate_inputs(inputs, "target", single=True)[0]
        _via_chain(parameters.get("query_chain"), "query_chain")
        _via_chain(parameters.get("target_chain"), "target_chain")
        _via_kind_args(parameters)
        q_name, t_name = _via_staged_names([query, target])
        q_stem = _via_output_stem(q_name)
        t_stem = _via_output_stem(t_name)
        alignment = _result("via_align", f"{q_stem}_vs_{t_stem}.tsv")
        if adapter == "via_align":
            return {"alignment_tsv": [alignment]}
        q_chain = _via_chain_for_structure(
            workspace, query, parameters.get("query_chain"), "query_chain"
        )
        t_chain = _via_chain_for_structure(
            workspace, target, parameters.get("target_chain"), "target_chain"
        )
        q_label = f"{q_stem}_{q_chain}" if q_chain else q_stem
        t_label = f"{t_stem}_{t_chain}" if t_chain else t_stem
        pdb = _result(
            "via_align",
            "superposed",
            f"{q_stem}_vs_{t_stem}",
            f"{q_label}+{t_label}.pdb",
        )
        return {"alignment_tsv": [alignment], "superposed_pdb": [pdb]}

    if adapter == "via_align_search":
        query = _via_validate_inputs(inputs, "query", single=True)[0]
        _via_validate_inputs(inputs, "targets", single=False)
        _via_chain(parameters.get("query_chain"), "query_chain")
        _via_kind_args(parameters)
        _via_hit_args(parameters, allow_exhaustive=True)
        q_stem = _via_output_stem(query)
        return {"hits_tsv": [_result("via_align", f"{q_stem}_search.tsv")]}

    if adapter == "via_align_all_vs_all":
        _via_validate_inputs(inputs, "structures", single=False)
        _via_kind_args(parameters)
        _via_hit_args(parameters, allow_exhaustive=False)
        return {"hits_tsv": [_result("via_align", "all_vs_all.tsv")]}

    if adapter == "seurat_load_qc":
        manifest = _one(inputs, "manifest")
        conditions = _conditions(workspace, manifest, require_matrix=True)
        referenced = _manifest_input_paths(workspace, manifest)
        provided = set()
        for slot in ("features", "barcodes", "matrix"):
            provided.update(_values(inputs, slot))
        missing = referenced - provided
        if missing:
            raise AdapterError(
                "The manifest references files that are not declared as features/barcodes/matrix inputs: "
                + ", ".join(sorted(missing))
            )
        return {
            "qc_objects": [_data(f"{condition}_qc.rds") for condition in conditions],
            "session_info": [_data("sessionInfo_qc.txt")],
        }

    if adapter == "seurat_normalize_hvg":
        conditions = _conditions(workspace, _one(inputs, "manifest"))
        _require_inputs(
            inputs, "qc_objects", [_data(f"{condition}_qc.rds") for condition in conditions]
        )
        return {
            "norm_objects": [_data(f"{condition}_norm.rds") for condition in conditions],
            "session_info": [_data("sessionInfo_norm.txt")],
        }

    if adapter == "seurat_hvg_report":
        conditions = _conditions(workspace, _one(inputs, "manifest"))
        _require_inputs(
            inputs,
            "norm_objects",
            [_data(f"{condition}_norm.rds") for condition in conditions],
        )
        plots: list[str] = []
        for condition in conditions:
            plots.extend(
                [
                    _data(f"{condition}_vfplot.png"),
                    _data(f"{condition}_vfplot_labeled.png"),
                ]
            )
        return {
            "hvg_tables": [_data(f"{condition}_hvgs.csv") for condition in conditions],
            "hvg_plots": plots,
            "membership": [_data("hvg_membership.csv")],
            "session_info": [_data("sessionInfo_hvg_report.txt")],
        }

    if adapter == "seurat_integrate_rpca":
        conditions = _conditions(workspace, _one(inputs, "manifest"))
        _require_inputs(
            inputs,
            "norm_objects",
            [_data(f"{condition}_norm.rds") for condition in conditions],
        )
        return {
            "integration_features": [_data("integration_features.txt")],
            "elbow_plots": [_data(f"{condition}_elbow.png") for condition in conditions],
            "prepped_objects": [_data(f"{condition}_prepped.rds") for condition in conditions],
            "integrated_object": [_data("integrated.rds")],
            "session_info": [_data("sessionInfo_integrate.txt")],
        }

    if adapter == "seurat_cluster":
        _require_inputs(inputs, "integrated_object", [_data("integrated.rds")])
        return {
            "clustered_object": [_data("integrated_clustered.rds")],
            "elbow_plot": [_data("integrated_elbow.png")],
            "tsne_clusters": [_data("tsne_clusters.png")],
            "tsne_condition": [_data("tsne_condition.png")],
            "resolution_scan": [_data("resolution_scan.csv")],
            "cluster_sizes": [_data("cluster_sizes.csv")],
            "session_info": [_data("sessionInfo_cluster.txt")],
        }

    if adapter == "seurat_annotate":
        _require_inputs(
            inputs, "clustered_object", [_data("integrated_clustered.rds")]
        )
        _one(inputs, "markers")
        return {
            "annotated_object": [_data("integrated_annotated.rds")],
            "celltype_evidence": [_data("celltype_evidence.csv")],
            "tsne_celltypes": [_data("tsne_celltypes.png")],
            "session_info": [_data("sessionInfo_annotate.txt")],
        }

    if adapter == _GEO_ADAPTER:
        accession = _geo_accession(parameters)
        files = _geo_list_files(accession)
        return {
            "downloaded_files": [
                _data("geo", accession, name) for name in files
            ]
        }

    if adapter == "sra_prefetch":
        accession = _accession(parameters)
        return {"sra_archive": [_data("sra", accession, f"{accession}.sra")]}

    if adapter in {"sra_fasterq_paired", "sra_fasterq_single"}:
        accession = _accession(parameters)
        base = _data("sra", accession, "fastq", accession)
        if adapter == "sra_fasterq_paired":
            return {"fastq_1": [f"{base}_1.fastq"], "fastq_2": [f"{base}_2.fastq"]}
        return {"fastq": [f"{base}.fastq"]}

    raise AdapterError(f"No output contract for adapter {adapter!r}.")


# --- host preparation -----------------------------------------------------


def _copy_input(context: AdapterContext, rel: str, target_rel: str) -> None:
    _, source = resolve_workspace_path(
        context.workspace, rel, allow_empty=False, must_exist=True
    )
    _, target = resolve_workspace_path(context.workspace, target_rel, allow_empty=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target.parent, 0o777)
    except OSError:
        pass
    if source.resolve() != target.resolve():
        shutil.copyfile(source, target)
    try:
        os.chmod(target, 0o644)
    except OSError:
        pass


def _mkdir_shared(context: AdapterContext, rel: str) -> None:
    _, host = resolve_workspace_path(context.workspace, rel, allow_empty=False)
    host.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(host, 0o777)
    except OSError:
        pass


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
        return

    if adapter in {"via_align", "via_align_superpose"}:
        query = _one(context.inputs, "query")
        target = _one(context.inputs, "target")
        _via_stage_files(
            context,
            _via_stage_dir(adapter),
            list(zip([query, target], _via_staged_names([query, target]))),
        )
        return

    if adapter == "via_align_search":
        query = _one(context.inputs, "query")
        _via_stage_files(
            context,
            _via_stage_dir(adapter),
            [(query, _via_staged_names([query])[0])],
        )
        targets = _values(context.inputs, "targets")
        _via_stage_files(
            context,
            _via_search_targets_dir(),
            list(zip(targets, _via_staged_names(targets))),
        )
        return

    if adapter == "via_align_all_vs_all":
        structures = _values(context.inputs, "structures")
        _via_stage_files(
            context,
            _via_stage_dir(adapter),
            list(zip(structures, _via_staged_names(structures))),
        )
        return

    if adapter in _SEURAT_SCRIPTS:
        script_name = _SEURAT_SCRIPTS[adapter]
        source = Path(__file__).parent / "seurat_scripts" / script_name
        if not source.is_file():
            raise AdapterError(f"Reviewed Seurat script is missing: {source}")
        _, target = resolve_workspace_path(
            context.workspace, _data(script_name), allow_empty=False
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(target.parent, 0o777)
        except OSError:
            pass
        shutil.copyfile(source, target)
        try:
            os.chmod(target, 0o644)
        except OSError:
            pass

        if adapter in {
            "seurat_load_qc",
            "seurat_normalize_hvg",
            "seurat_hvg_report",
            "seurat_integrate_rpca",
        }:
            manifest = _one(context.inputs, "manifest")
            _copy_input(context, manifest, _data("samples.tsv"))
        if adapter == "seurat_annotate":
            _copy_input(context, _one(context.inputs, "markers"), _data("markers.tsv"))
        return

    if adapter == _GEO_ADAPTER:
        accession = _geo_accession(context.parameters)
        _mkdir_shared(context, _data("geo", accession))
        return

    if adapter == "sra_prefetch":
        _mkdir_shared(context, _data("sra"))
        return

    if adapter in {"sra_fasterq_paired", "sra_fasterq_single"}:
        accession = _accession(context.parameters)
        _mkdir_shared(context, _data("sra", accession, "fastq"))
        _mkdir_shared(context, _data("sra", accession, "tmp"))
        return


# --- argv -----------------------------------------------------------------


def _is_container_command(command: list[str]) -> bool:
    if len(command) < 2:
        return False
    binary = Path(command[0]).name
    return binary in {"docker", "podman", "podman-remote"} and command[1] in {
        "create",
        "run",
    }


def step_command(step) -> list[str]:
    """Return the full container command executed for a run step.

    Newer rows store the complete ``podman run ...`` argv. Older rows stored
    only the inner tool argv, so rebuild the wrapper from the step's recorded
    container name and resources; historical rows with no argv also fall back
    to rebuilding the inner command from the stored adapter inputs/outputs.
    """
    recorded = [str(part) for part in (getattr(step, "command", None) or [])]
    if _is_container_command(recorded):
        return recorded
    try:
        spec = build_command(
            step.tool_version.adapter,
            step.parameters or {},
            step.input_paths or {},
            step.outputs or {},
        )
    except Exception:  # noqa: BLE001 - historical rows may lack contract fields
        return recorded
    inner = recorded or [str(part) for part in spec.argv]
    if not inner:
        return []
    container_name = getattr(step, "container_name", "")
    if not container_name:
        return inner
    try:
        from services.paths import workspace_root
        from services.podman import PodmanClient

        run = step.run
        resources = step.resources or {}
        command = PodmanClient().build_run_command(
            name=container_name,
            image=f"{step.tool_version.image_repository}:{step.tool_version.image_tag}",
            argv=inner,
            host_workspace=workspace_root(run.workspace),
            memory_gb=float(resources.get("memory_gb", 2)),
            cpus=float(resources.get("cpu", 1)),
            network=step.network,
            mount_point=spec.mount_point,
            mount_subdir=spec.mount_subdir,
            env=spec.env,
        )
    except Exception:  # noqa: BLE001 - keep showing the inner command
        return inner
    return [str(part) for part in command]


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

    if adapter in _SEURAT_SCRIPTS:
        script_name = _SEURAT_SCRIPTS[adapter]
        return CommandSpec(
            ["Rscript", _container(script_name, "/data")],
            mount_point="/data",
            mount_subdir="data",
            env=_seurat_env(adapter, parameters),
        )

    if adapter in {"via_align", "via_align_superpose"}:
        query = _one(inputs, "query")
        target = _one(inputs, "target")
        stage = _via_stage_dir(adapter)
        q_name, t_name = _via_staged_names([query, target])
        query_arg = _container(join_relative(stage, q_name))
        target_arg = _container(join_relative(stage, t_name))
        query_arg = _via_with_chain(
            query_arg, _via_chain(parameters.get("query_chain"), "query_chain")
        )
        target_arg = _via_with_chain(
            target_arg, _via_chain(parameters.get("target_chain"), "target_chain")
        )
        argv = ["via-align", query_arg, target_arg, "--alignment", "--residues"]
        argv.extend(_via_kind_args(parameters))
        argv.extend(["--threads", str(_threads(parameters))])
        if adapter == "via_align_superpose":
            superposed = outputs["superposed_pdb"][0]
            superpose_dir = superposed.rsplit("/", 1)[0]
            argv.extend(["--superpose", _container(superpose_dir), "--matrix"])
        argv.extend(["-o", _container(outputs["alignment_tsv"][0])])
        return CommandSpec(argv)

    if adapter == "via_align_search":
        query = _one(inputs, "query")
        stage = _via_stage_dir(adapter)
        query_arg = _container(
            join_relative(stage, _via_staged_names([query])[0])
        )
        query_arg = _via_with_chain(
            query_arg, _via_chain(parameters.get("query_chain"), "query_chain")
        )
        argv = [
            "via-align",
            query_arg,
            _container(_via_search_targets_dir()),
            "--alignment",
            "--residues",
            "--no-cache",
        ]
        argv.extend(_via_hit_args(parameters, allow_exhaustive=True))
        argv.extend(_via_kind_args(parameters))
        argv.extend(["-o", _container(outputs["hits_tsv"][0])])
        return CommandSpec(argv)

    if adapter == "via_align_all_vs_all":
        argv = [
            "via-align",
            _container(_via_stage_dir(adapter)),
            "--alignment",
            "--residues",
            "--no-cache",
        ]
        argv.extend(_via_hit_args(parameters, allow_exhaustive=False))
        argv.extend(_via_kind_args(parameters))
        argv.extend(["-o", _container(outputs["hits_tsv"][0])])
        return CommandSpec(argv)

    if adapter == _GEO_ADAPTER:
        accession = _geo_accession(parameters)
        prefix = f"{_data('geo', accession)}/"
        names: list[str] = []
        for path in outputs.get("downloaded_files") or []:
            if not path.startswith(prefix):
                raise AdapterError("GEO output path escaped its accession directory.")
            name = display_name(path)
            if not _GEO_FILE_RE.fullmatch(name):
                raise AdapterError(f"Unsafe GEO output name: {name!r}")
            names.append(name)
        if not names:
            raise AdapterError("GEO download has no files to fetch.")
        return CommandSpec(
            [
                "python",
                "-c",
                GEO_DOWNLOAD_SCRIPT,
                _geo_suppl_url(accession),
                _container(_data("geo", accession)),
                *names,
            ]
        )

    if adapter == "sra_prefetch":
        accession = _accession(parameters)
        return CommandSpec(
            [
                "prefetch",
                accession,
                "-O",
                _container(_data("sra")),
            ]
        )

    if adapter in {"sra_fasterq_paired", "sra_fasterq_single"}:
        accession = _accession(parameters)
        outdir = _container(_data("sra", accession, "fastq"))
        tempdir = _container(_data("sra", accession, "tmp"))
        source = (
            _container(_one(inputs, "sra_archive"))
            if _values(inputs, "sra_archive")
            else accession
        )
        argv = [
            "fasterq-dump",
            source,
            "--outdir",
            outdir,
            "-t",
            tempdir,
            "-e",
            str(_threads(parameters, default=4)),
            "-f",
        ]
        if adapter == "sra_fasterq_paired":
            argv.append("--split-3")
        return CommandSpec(argv)

    raise AdapterError(f"No command contract for adapter {adapter!r}.")


GEO_DOWNLOAD_SCRIPT = r"""
import os
import sys
import urllib.request
from urllib.parse import quote

base, outdir, *names = sys.argv[1:]
if not base.rstrip("/").startswith("https://ftp.ncbi.nlm.nih.gov/geo/samples/"):
    raise SystemExit("refusing non-GEO download base")
os.makedirs(outdir, exist_ok=True)
for name in names:
    if os.path.basename(name) != name or not name.endswith(".gz"):
        raise SystemExit(f"unsafe GEO file name: {name}")
    url = base.rstrip("/") + "/" + quote(name)
    target = os.path.join(outdir, name)
    partial = target + ".part"
    offset = os.path.getsize(partial) if os.path.exists(partial) else 0
    headers = {"User-Agent": "DNALinux/1.0"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=120) as response:
        status = getattr(response, "status", 200)
        mode = "ab" if offset and status == 206 else "wb"
        if mode == "wb":
            offset = 0
        with open(partial, mode) as handle:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
    if os.path.getsize(partial) == 0:
        raise SystemExit(f"empty download: {name}")
    os.replace(partial, target)
    print(f"downloaded {name} ({os.path.getsize(target)} bytes)")
"""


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
    mount_point: str = "/workspace",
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
                        ["samtools", "quickcheck", "-v", _container(rel, mount_point)]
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
            elif adapter == _GEO_ADAPTER and rel.endswith(".gz"):
                with open(host, "rb") as handle:
                    magic = handle.read(2)
                readable = magic == b"\x1f\x8b"
                if readable:
                    try:
                        with gzip.open(host, "rb") as handle:
                            handle.read(1024)
                    except (OSError, EOFError):
                        readable = False
                add(
                    f"{group}:{rel}:gzip",
                    readable,
                    "gzip stream readable." if readable else "Not a readable gzip file.",
                )
            elif adapter in _SEURAT_SCRIPTS and rel.endswith(".rds"):
                with open(host, "rb") as handle:
                    magic = handle.read(6)
                serialized = (
                    magic[:2] == b"\x1f\x8b"
                    or magic[:3] == b"BZh"
                    or magic[:6] == b"\xfd7zXZ\x00"
                    or magic[:2] == b"X\n"
                )
                add(
                    f"{group}:{rel}:rds",
                    serialized,
                    "Serialized RDS header present." if serialized else "Not an RDS file.",
                )
            elif adapter in _SEURAT_SCRIPTS and rel.endswith(".png"):
                with open(host, "rb") as handle:
                    magic = handle.read(8)
                add(
                    f"{group}:{rel}:png",
                    magic == b"\x89PNG\r\n\x1a\n",
                    "PNG magic present." if magic == b"\x89PNG\r\n\x1a\n" else "Not a PNG file.",
                )
            elif adapter in _SEURAT_SCRIPTS and rel.endswith(".csv"):
                with open(host, "r", encoding="utf-8", errors="replace", newline="") as handle:
                    header = next(csv.reader(handle), [])
                basename = Path(rel).name
                if basename == "resolution_scan.csv":
                    expected = {"resolution", "n_clusters"}
                elif basename == "cluster_sizes.csv":
                    expected = {"cluster", "Freq"}
                elif basename == "celltype_evidence.csv":
                    expected = {"assigned", "evidence_score", "flag"}
                else:
                    expected = {"gene"}
                present = set(header)
                add(
                    f"{group}:{rel}:csv",
                    expected <= present,
                    f"Expected columns {sorted(expected)}; found {sorted(present)}.",
                )
            elif adapter in _SEURAT_SCRIPTS and rel.endswith(".txt"):
                with open(host, "r", encoding="utf-8", errors="replace") as handle:
                    first = handle.readline().strip()
                basename = Path(rel).name
                if basename.startswith("sessionInfo"):
                    ok = first.startswith("R version")
                    message = "R session information present." if ok else "Missing R session information."
                else:
                    ok = bool(first)
                    message = "Non-empty text output." if ok else "Empty text output."
                add(f"{group}:{rel}:text", ok, message)
            elif adapter in _VIA_ADAPTERS and rel.endswith(".tsv"):
                try:
                    with host.open(
                        "r", encoding="utf-8", errors="replace"
                    ) as handle:
                        header_line = handle.readline().rstrip("\r\n")
                        first_row = handle.readline().rstrip("\r\n")
                except OSError as exc:
                    add(f"{group}:{rel}:tsv", False, str(exc))
                else:
                    header = header_line.split("\t") if header_line else []
                    expected = set(_VIA_TSV_COLUMNS)
                    if adapter == "via_align_superpose":
                        expected |= _VIA_SUPERPOSE_COLUMNS
                    missing = expected - set(header)
                    add(
                        f"{group}:{rel}:tsv_header",
                        not missing,
                        "Expected TSV columns present."
                        if not missing
                        else "Missing TSV columns: " + ", ".join(sorted(missing)),
                    )
                    if first_row:
                        columns_ok = len(first_row.split("\t")) == len(header)
                        add(
                            f"{group}:{rel}:tsv_columns",
                            columns_ok,
                            "Result row matches header width."
                            if columns_ok
                            else "Result row width does not match the header.",
                        )
                    elif adapter in {"via_align", "via_align_superpose"}:
                        add(
                            f"{group}:{rel}:tsv_rows",
                            False,
                            "Pairwise alignment produced no result row.",
                        )
                    else:
                        add(
                            f"{group}:{rel}:tsv_rows",
                            True,
                            "Header-only table (no hits).",
                        )
            elif adapter == "via_align_superpose" and rel.endswith(".pdb"):
                chains: set[str] = set()
                remark = False
                try:
                    with host.open(
                        "r", encoding="utf-8", errors="replace"
                    ) as handle:
                        for line in handle:
                            if line.startswith("REMARK   1 CHAIN "):
                                remark = True
                            elif line.startswith("ATOM") and len(line) > 21:
                                chains.add(line[21])
                            if remark and {"A", "B"} <= chains:
                                break
                except OSError as exc:
                    add(f"{group}:{rel}:superposed_pdb", False, str(exc))
                else:
                    ok = remark and {"A", "B"} <= chains
                    add(
                        f"{group}:{rel}:superposed_pdb",
                        ok,
                        "Superposed PDB contains chain A and chain B atoms."
                        if ok
                        else "Superposed PDB lacks chain A/B atoms or remark.",
                    )
            elif adapter == "sra_prefetch" and rel.endswith(".sra"):
                if container_check is not None:
                    exit_code, output = container_check(
                        ["vdb-validate", _container(rel, mount_point)]
                    )
                    add(
                        f"{group}:{rel}:vdb_validate",
                        exit_code == 0,
                        output.strip()[:500] or f"exit {exit_code}",
                    )
            elif adapter in _SRA_ADAPTERS and rel.endswith(".fastq"):
                with open(host, "r", encoding="utf-8", errors="replace") as handle:
                    lines = [handle.readline() for _ in range(4)]
                ok = (
                    lines[0].startswith("@")
                    and bool(lines[1].strip())
                    and lines[2].startswith("+")
                )
                add(
                    f"{group}:{rel}:fastq",
                    ok,
                    "FASTQ record header present." if ok else "Not a FASTQ file.",
                )

    return checks


def validation_ok(checks: list[dict]) -> bool:
    return all(check["ok"] for check in checks)
