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
_SCRNA_QC_ADAPTERS = {"scrna_qc_h5", "scrna_qc_mtx"}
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
_BIO_LIGAND_RE = re.compile(r"^[A-Za-z0-9]{1,5}$")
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
_BIO_SEQ_RE = re.compile(
    r"\.(?:fasta|fa|fna|faa|fas|ffn|frn|fastq|fq|gb|gbk|genbank|embl)(?:\.gz)?$",
    re.IGNORECASE,
)
_BIO_ALIGNMENT_RE = re.compile(
    r"\.(?:fasta|fa|fna|faa|fas|ffn|frn|clustal|aln|phy|phylip|nex|nexus)(?:\.gz)?$",
    re.IGNORECASE,
)
_BIO_TREE_RE = re.compile(
    r"\.(?:nwk|newick|tre|tree|treefile|dnd|nex|nexus|xml)(?:\.gz)?$", re.IGNORECASE
)
_BIO_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_BIO_ACCESSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.]{0,62}$")
_BIO_ENZYME_RE = re.compile(r"^[A-Za-z0-9_]+(?:,[A-Za-z0-9_]+)*$")
_BIO_OUTPUT_EXT = {
    "fasta": "fasta",
    "fastq": "fastq",
    "genbank": "gb",
    "embl": "embl",
    "clustal": "aln",
    "phylip": "phy",
    "phylip-relaxed": "phy",
    "nexus": "nex",
}
_BIO_OUTPUT_FORMATS = set(_BIO_OUTPUT_EXT)
_BIO_INPUT_FORMATS = {"auto"} | _BIO_OUTPUT_FORMATS
_BIO_ALIGN_INPUT_FORMATS = {"fasta", "clustal", "phylip", "phylip-relaxed", "nexus"}
_BIO_TREE_FORMATS = {"newick", "nexus", "phyloxml"}
_BIO_TREE_BUILDERS = {"biopython_tree", "biopython_consensus_tree"}
_BIO_TREE_MODELS = {
    "identity",
    "blastn",
    "megablast",
    "trans",
    "blosum62",
    "blastp",
    "dayhoff",
}
_BIO_REPORT_CHECKS = {
    "biopython_consensus_tree": (
        lambda report: report.get("tree_count", 0) > 1 and report.get("taxa"),
        "Consensus report",
    ),
    "biopython_codon_usage": (
        lambda report: report.get("codon_count", 0) > 0 and report.get("codons"),
        "Codon usage",
    ),
    "biopython_contacts": (
        # Two chains that do not touch are a valid result.
        lambda report: "pairs" in report or report.get("ligands"),
        "Contacts",
    ),
}
_PYDOCK_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_PYDOCK_JOB_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")
_PYDOCK_PDB_RE = re.compile(r"\.(?:pdb|ent)$", re.IGNORECASE)
_PYDOCK_SMI_RE = re.compile(r"\.smi$", re.IGNORECASE)
_PYDOCK_LIGAND_RE = re.compile(
    r"\.(?:db2|db2\.gz|db2\.tgz|txt)$", re.IGNORECASE
)
_PYDOCK_POSE_RE = re.compile(r"\.mol2(?:\.gz)?$", re.IGNORECASE)
_PYDOCK_DOCKFILES = (
    "INDOCK",
    "settings.yaml",
    "rec.pdb",
    "rec.crg.pdb",
    "xtal-lig.pdb",
    "trim.electrostatics.phi",
    "phi.size",
    "ligand.desolv.heavy",
    "ligand.desolv.hydrogen",
    "matching_spheres.sph",
    "vdw.bmp",
    "vdw.vdw",
    "vdw.parms.amb.mindock",
)
_PYDOCK_REQUIRED_DOCKFILES = {
    "INDOCK",
    "matching_spheres.sph",
    "rec.crg.pdb",
    "vdw.vdw",
    "vdw.parms.amb.mindock",
}
_PYDOCK_VISUALIZATION = (
    "vdw_energies_repulsive.dx",
    "vdw_energies_attractive.dx",
    "vdw.dx",
    "ligdesolv.dx",
    "trim_electrostatics.dx",
    "matching_spheres.pdb",
    "rec.crg.pdb",
    "xtal-lig.pdb",
)

_PROTEIN_FIGURE_ADAPTERS = {
    "protein_figure_render",
    "protein_figure_highlight",
}
_PROTEIN_FIGURE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_PROTEIN_FIGURE_STRUCTURE_RE = re.compile(
    r"\.(?:pdb|ent|cif|mmcif)$", re.IGNORECASE
)
_PROTEIN_FIGURE_SELECTION_RE = re.compile(r"^[A-Za-z0-9 ._+,/():-]*$")
_PROTEIN_FIGURE_STYLES = {
    "cartoon",
    "surface",
    "cartoon_surface",
    "sticks",
    "spheres",
}
_PROTEIN_FIGURE_RENDER_COLORS = {"chain", "secondary_structure", "spectrum", "b_factor"}
_PROTEIN_FIGURE_HIGHLIGHT_COLORS = _PROTEIN_FIGURE_RENDER_COLORS | {"gray"}
_PROTEIN_FIGURE_BACKGROUNDS = {"white", "black", "transparent"}
_PROTEIN_FIGURE_ACCENTS = {
    "red",
    "orange",
    "yellow",
    "green",
    "cyan",
    "blue",
    "magenta",
    "purple",
    "salmon",
    "violet",
}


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


_BIO_STEM_SUFFIXES = (
    ".fasta",
    ".fastq",
    ".genbank",
    ".phylip",
    ".clustal",
    ".mmcif",
    ".fasta",
    ".fa",
    ".fna",
    ".faa",
    ".fas",
    ".ffn",
    ".frn",
    ".fq",
    ".gb",
    ".gbk",
    ".embl",
    ".aln",
    ".phy",
    ".nex",
    ".nexus",
    ".pdb",
    ".ent",
    ".cif",
    ".nwk",
    ".newick",
    ".tre",
    ".tree",
    ".treefile",
    ".dnd",
    ".xml",
)


def _bio_stem(rel: str) -> str:
    name = display_name(rel)
    if name.lower().endswith(".gz"):
        name = name[:-3]
    lower = name.lower()
    for suffix in sorted(_BIO_STEM_SUFFIXES, key=len, reverse=True):
        if lower.endswith(suffix):
            name = name[: -len(suffix)]
            break
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._-")
    return (safe or "sequence")[:80]


def _bio_require_ext(rel: str, pattern: re.Pattern, message: str) -> str:
    name = display_name(rel)
    if not pattern.search(name):
        raise AdapterError(f"{name!r} {message}")
    return rel


def _bio_seq_file(rel: str) -> str:
    return _bio_require_ext(
        rel,
        _BIO_SEQ_RE,
        "must be FASTA, FASTQ, GenBank, or EMBL, optionally .gz.",
    )


def _bio_convert_file(rel: str) -> str:
    if _BIO_SEQ_RE.search(display_name(rel)) or _BIO_ALIGNMENT_RE.search(
        display_name(rel)
    ):
        return rel
    raise AdapterError(
        f"{display_name(rel)!r} must be FASTA, FASTQ, GenBank, EMBL, Clustal, "
        "PHYLIP, or NEXUS, optionally .gz."
    )


def _bio_alignment_file(rel: str) -> str:
    return _bio_require_ext(
        rel,
        _BIO_ALIGNMENT_RE,
        "must be an alignment in FASTA, Clustal, PHYLIP, or NEXUS format, optionally .gz.",
    )


def _bio_tree_file(rel: str) -> str:
    return _bio_require_ext(
        rel,
        _BIO_TREE_RE,
        "must be a tree file (.nwk, .newick, .tre, .tree, .treefile, .dnd, .nex, "
        ".nexus, or .xml), optionally .gz.",
    )


def _bio_structure_file(rel: str) -> str:
    if not _VIA_STRUCTURE_RE.search(display_name(rel)):
        raise AdapterError(
            f"Structure file {display_name(rel)!r} must be PDB or mmCIF "
            "(.pdb, .ent, .cif, .mmcif), optionally .gz."
        )
    return rel


def _bio_contacts(parameters: dict) -> tuple[str, str, str]:
    """The ligand name or the two chains to look at; all empty means every ligand."""
    ligand, chain_a, chain_b = (
        str(parameters.get(key) or "").strip() for key in ("ligand", "chain_a", "chain_b")
    )
    if ligand and not _BIO_LIGAND_RE.fullmatch(ligand):
        raise AdapterError("ligand must be a residue name of 1-5 letters or digits, such as HEM.")
    if bool(chain_a) != bool(chain_b):
        raise AdapterError("chain_a and chain_b must be provided together.")
    for chain in (chain_a, chain_b):
        if chain and not _VIA_CHAIN_RE.fullmatch(chain):
            raise AdapterError("A chain must be a 1-4 character alphanumeric identifier.")
    if chain_a and chain_a == chain_b:
        raise AdapterError("chain_a and chain_b must be different chains.")
    if ligand and chain_a:
        raise AdapterError("Provide ligand, or chain_a and chain_b, but not both.")
    return ligand, chain_a, chain_b


def _bio_email(parameters: dict) -> str:
    email = str(parameters.get("email") or "").strip()
    if len(email) > 254 or not _BIO_EMAIL_RE.fullmatch(email):
        raise AdapterError("email must be a valid contact address for NCBI.")
    return email


def _bio_choice(
    parameters: dict, key: str, allowed: set[str] | tuple[str, ...], default: str
) -> str:
    value = str(parameters.get(key, default) or default)
    if value not in allowed:
        raise AdapterError(f"{key} must be one of: {', '.join(sorted(allowed))}.")
    return value


def _bio_accession(parameters: dict) -> str:
    accession = str(parameters.get("accession") or "").strip()
    if not _BIO_ACCESSION_RE.fullmatch(accession) or ".." in accession:
        raise AdapterError("accession must be a valid NCBI accession (letters, digits, underscore, dot).")
    return accession


def _bio_enzymes(parameters: dict) -> str:
    value = str(parameters.get("enzymes", "EcoRI") or "EcoRI").strip()
    if len(value) > 500 or not _BIO_ENZYME_RE.fullmatch(value):
        raise AdapterError(
            "enzymes must be a comma-separated list of Biopython enzyme names."
        )
    return value


def _pydock_name(parameters: dict, key: str, default: str, pattern: re.Pattern) -> str:
    value = str(parameters.get(key, default) or default).strip()
    if not pattern.fullmatch(value):
        raise AdapterError(f"{key} contains unsupported characters.")
    return value


def _pydock_receptor_file(rel: str) -> str:
    if not _PYDOCK_PDB_RE.search(display_name(rel)):
        raise AdapterError(
            f"Structure file {display_name(rel)!r} must be a PDB (.pdb or .ent)."
        )
    return rel


def _pydock_ligand_source(inputs: dict, parameters: dict) -> tuple[str, str]:
    files = _values(inputs, "smiles_file")
    smiles = str(parameters.get("smiles") or "").strip()
    if len(files) > 1:
        raise AdapterError("smiles_file slot requires exactly one path.")
    if bool(files) == bool(smiles):
        raise AdapterError(
            "Provide exactly one of the smiles_file slot or the smiles parameter."
        )
    if files:
        rel = files[0]
        if not _PYDOCK_SMI_RE.search(display_name(rel)):
            raise AdapterError(f"{display_name(rel)!r} must be a .smi file.")
        return "file", rel
    if len(smiles) > 2000:
        raise AdapterError("smiles must be at most 2000 characters.")
    return "smiles", smiles


def _pydock_ligand_output(inputs: dict, parameters: dict) -> str:
    kind, value = _pydock_ligand_source(inputs, parameters)
    explicit = parameters.get("name")
    if explicit:
        stem = _pydock_name(parameters, "name", "ligands", _PYDOCK_NAME_RE)
    elif kind == "file":
        stem = display_name(value)
        stem = re.sub(r"\.smi$", "", stem, flags=re.IGNORECASE)
        stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._-") or "ligands"
        stem = stem[:64]
    else:
        stem = "ligands"
    return _result("pydock", "ligands", f"{stem}.db2.gz")


def _pydock_dockfiles_dir(inputs: dict) -> str:
    paths = _values(inputs, "dockfiles")
    if not paths:
        raise AdapterError("At least one dockfiles path is required.")
    directories = {path.rsplit("/", 1)[0] if "/" in path else "" for path in paths}
    if len(directories) != 1 or not next(iter(directories)):
        raise AdapterError("All dockfiles must be in one directory.")
    names = {display_name(path) for path in paths}
    missing = _PYDOCK_REQUIRED_DOCKFILES - names
    if missing:
        raise AdapterError(
            "Dockfiles are missing required files: " + ", ".join(sorted(missing))
        )
    return next(iter(directories))


def _pydock_ligands(paths: list[str]) -> list[str]:
    if not paths:
        raise AdapterError("At least one ligand input is required.")
    for path in paths:
        if not _PYDOCK_LIGAND_RE.search(display_name(path)):
            raise AdapterError(
                f"Ligand input {display_name(path)!r} must be a .db2, .db2.gz, "
                ".db2.tgz, or .txt bundle list."
            )
    return paths


def _pydock_pose_file(rel: str) -> str:
    if not _PYDOCK_POSE_RE.search(display_name(rel)):
        raise AdapterError(
            f"Pose file {display_name(rel)!r} must be a .mol2 or .mol2.gz file."
        )
    return rel


def _pydock_keep_het_tokens(parameters: dict) -> list[str]:
    value = str(parameters.get("keep_het", "") or "").strip()
    if not value:
        return []
    if len(value) > 100 or not re.fullmatch(r"[A-Za-z0-9 ]+", value):
        raise AdapterError("keep_het must be space-separated residue names.")
    return value.split()


def _pydock_charge_args(parameters: dict) -> list[str]:
    value = str(parameters.get("charge") or "").strip()
    if not value:
        return []
    values = [part for part in re.split(r"[ ,]+", value) if part]
    for part in values:
        if not re.fullmatch(r"-?[0-4]", part):
            raise AdapterError("charge values must be integers from -4 to 4.")
    return ["--charge", *values]


def _protein_figure_name(parameters: dict, default: str) -> str:
    value = str(parameters.get("output_name", default) or default)
    if not _PROTEIN_FIGURE_NAME_RE.fullmatch(value):
        raise AdapterError(
            "output_name must start with an alphanumeric character and contain "
            "only letters, digits, underscore, dot, or hyphen."
        )
    return value


def _protein_figure_structure(rel: str) -> str:
    if not _PROTEIN_FIGURE_STRUCTURE_RE.search(rel):
        raise AdapterError(
            "Protein Figure requires a .pdb, .ent, .cif, or .mmcif structure file."
        )
    return rel


def _protein_figure_selection(parameters: dict, *, required: bool) -> str:
    raw = parameters.get("selection")
    value = "" if raw is None else str(raw).strip()
    if required and not value:
        raise AdapterError("selection is required for the highlight operation.")
    if len(value) > 200 or not _PROTEIN_FIGURE_SELECTION_RE.fullmatch(value):
        raise AdapterError(
            "selection must be a PyMOL selection of at most 200 safe characters."
        )
    return value


def _protein_figure_choice(
    parameters: dict, key: str, allowed: set[str], default: str
) -> str:
    value = str(parameters.get(key, default) or default)
    if value not in allowed:
        raise AdapterError(
            f"{key} must be one of: {', '.join(sorted(allowed))}."
        )
    return value


def _protein_figure_dimensions(parameters: dict) -> tuple[int, int, int]:
    width = int(parameters.get("width", 1600))
    height = int(parameters.get("height", 1600))
    dpi = int(parameters.get("dpi", 300))
    if not 200 <= width <= 4000 or not 200 <= height <= 4000:
        raise AdapterError("width and height must be between 200 and 4000 pixels.")
    if not 72 <= dpi <= 600:
        raise AdapterError("dpi must be between 72 and 600.")
    return width, height, dpi


def _protein_figure_transparency(parameters: dict) -> float:
    value = float(parameters.get("surface_transparency", 0.5))
    if value < 0 or value > 1:
        raise AdapterError("surface_transparency must be between 0 and 1.")
    return value


def _protein_figure_environment(parameters: dict) -> float:
    value = float(parameters.get("environment_radius", 0))
    if value < 0 or value > 20:
        raise AdapterError("environment_radius must be between 0 and 20 angstroms.")
    return value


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


def _scrna_qc_sample(adapter: str, parameters: dict, inputs: dict) -> str:
    """Check the input file types and return the name used for the results."""
    if adapter == "scrna_qc_h5":
        counts = display_name(_one(inputs, "counts"))
        if not counts.lower().endswith((".h5ad", ".h5")):
            raise AdapterError("counts must be a .h5ad or 10x .h5 file.")
        default = counts.rsplit(".", 1)[0]
    else:
        for slot, extension in (("features", "tsv"), ("barcodes", "tsv"), ("matrix", "mtx")):
            name = display_name(_one(inputs, slot)).lower()
            if not name.endswith((f".{extension}", f".{extension}.gz")):
                raise AdapterError(f"{slot} must be a .{extension} or .{extension}.gz file.")
        matrix = display_name(_one(inputs, "matrix"))
        default = re.sub(r"[._-]?matrix$", "", re.sub(r"(?i)\.mtx(\.gz)?$", "", matrix))
    sample = str(parameters.get("sample_name") or "").strip()
    if not sample:
        sample = re.sub(r"[^A-Za-z0-9._-]+", "_", default).lstrip("._-")[:100] or "sample"
    if not _CONDITION_RE.fullmatch(sample):
        raise AdapterError(
            "sample_name may use letters, digits, '.', '_' and '-', and must start "
            "with a letter or digit."
        )
    return sample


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

    if adapter == "biopython_convert":
        source = _one(inputs, "input")
        _bio_convert_file(source)
        _bio_choice(parameters, "input_format", _BIO_INPUT_FORMATS, "auto")
        output_format = _bio_choice(
            parameters, "output_format", _BIO_OUTPUT_FORMATS, "fasta"
        )
        ext = _BIO_OUTPUT_EXT[output_format]
        return {
            "converted": [
                _result("biopython", f"{_bio_stem(source)}.{ext}")
            ]
        }

    if adapter == "biopython_seq_utils":
        sequences = _values(inputs, "sequences")
        if not sequences:
            raise AdapterError("Biopython requires at least one sequence file.")
        for path in sequences:
            _bio_seq_file(path)
        return {"metrics": [_result("biopython", "sequence_metrics.json")]}

    if adapter == "biopython_translate":
        sequences = _values(inputs, "sequences")
        if not sequences:
            raise AdapterError("Biopython requires at least one sequence file.")
        for path in sequences:
            _bio_seq_file(path)
        table = int(parameters.get("table", 1))
        if table < 1 or table > 33:
            raise AdapterError("table must be an NCBI genetic code table number (1-33).")
        if bool(parameters.get("cds", False)) and bool(
            parameters.get("to_stop", False)
        ):
            raise AdapterError("cds and to_stop cannot both be true.")
        return {"proteins": [_result("biopython", "translated.fasta")]}

    if adapter == "biopython_align":
        query = _one(inputs, "query")
        target = _one(inputs, "target")
        _bio_seq_file(query)
        _bio_seq_file(target)
        _bio_choice(parameters, "mode", {"global", "local"}, "global")
        return {
            "alignment": [
                _result(
                    "biopython",
                    f"{_bio_stem(query)}_vs_{_bio_stem(target)}_alignment.json",
                )
            ]
        }

    if adapter == "biopython_tree":
        alignment = _one(inputs, "alignment")
        _bio_alignment_file(alignment)
        input_format = _bio_choice(
            parameters,
            "input_format",
            _BIO_ALIGN_INPUT_FORMATS,
            "fasta",
        )
        method = _bio_choice(parameters, "method", {"nj", "upgma"}, "nj")
        model = _bio_choice(parameters, "model", _BIO_TREE_MODELS, "identity")
        del input_format, method, model
        stem = _bio_stem(alignment)
        return {
            "tree_newick": [_result("biopython", f"{stem}.nwk")],
            "tree_ascii": [_result("biopython", f"{stem}_tree.txt")],
        }

    if adapter == "biopython_tree_report":
        tree_path = _one(inputs, "tree")
        _bio_tree_file(tree_path)
        _bio_choice(parameters, "format", _BIO_TREE_FORMATS, "newick")
        taxon_a = str(parameters.get("taxon_a") or "").strip()
        taxon_b = str(parameters.get("taxon_b") or "").strip()
        if bool(taxon_a) != bool(taxon_b):
            raise AdapterError("taxon_a and taxon_b must be provided together.")
        return {
            "report": [
                _result("biopython", f"{_bio_stem(tree_path)}_tree_report.json")
            ]
        }

    if adapter == "biopython_protein_properties":
        sequences = _values(inputs, "sequences")
        if not sequences:
            raise AdapterError("Biopython requires at least one sequence file.")
        for path in sequences:
            _bio_seq_file(path)
        return {"properties": [_result("biopython", "protein_properties.json")]}

    if adapter == "biopython_tree_compare":
        tree_a = _bio_tree_file(_one(inputs, "tree_a"))
        tree_b = _bio_tree_file(_one(inputs, "tree_b"))
        return {
            "comparison": [
                _result(
                    "biopython",
                    f"{_bio_stem(tree_a)}_vs_{_bio_stem(tree_b)}_tree_comparison.json",
                )
            ]
        }

    if adapter == "biopython_consensus_tree":
        trees = _values(inputs, "trees")
        if not trees:
            raise AdapterError("A consensus requires at least one tree file.")
        for path in trees:
            _bio_tree_file(path)
        stem = _bio_stem(trees[0])
        if len(trees) > 1:
            stem += f"_and_{len(trees) - 1}_more"
        return {
            "tree_newick": [_result("biopython", f"{stem}_consensus.nwk")],
            "tree_ascii": [_result("biopython", f"{stem}_consensus.txt")],
            "report": [_result("biopython", f"{stem}_consensus.json")],
        }

    if adapter == "biopython_codon_usage":
        sequences = _values(inputs, "sequences")
        if not sequences:
            raise AdapterError("Biopython requires at least one sequence file.")
        for path in sequences:
            _bio_seq_file(path)
        return {"usage": [_result("biopython", "codon_usage.json")]}

    if adapter == "biopython_contacts":
        structure = _bio_structure_file(_one(inputs, "structure"))
        ligand, chain_a, chain_b = _bio_contacts(parameters)
        target = f"{chain_a}_{chain_b}" if chain_a else ligand or "ligand"
        return {
            "contacts": [
                _result("biopython", f"{_bio_stem(structure)}_{target}_contacts.json")
            ]
        }

    if adapter == "biopython_pdb":
        structure = _one(inputs, "structure")
        _bio_structure_file(structure)
        chain = parameters.get("chain")
        if chain is not None:
            chain = str(chain).strip()
            if chain and not _VIA_CHAIN_RE.fullmatch(chain):
                raise AdapterError(
                    "chain must be a 1-4 character alphanumeric chain identifier."
                )
        residue_a = parameters.get("residue_a")
        residue_b = parameters.get("residue_b")
        if (residue_a is None) != (residue_b is None):
            raise AdapterError("residue_a and residue_b must be provided together.")
        return {
            "report": [
                _result("biopython", f"{_bio_stem(structure)}_structure.json")
            ]
        }

    if adapter == "biopython_restriction":
        sequences = _values(inputs, "sequences")
        if not sequences:
            raise AdapterError("Biopython requires at least one sequence file.")
        for path in sequences:
            _bio_seq_file(path)
        _bio_enzymes(parameters)
        return {"sites": [_result("biopython", "restriction_sites.json")]}

    if adapter == "biopython_motifs":
        sequences = _values(inputs, "sequences")
        if not sequences:
            raise AdapterError("Biopython requires at least one sequence file.")
        for path in sequences:
            _bio_seq_file(path)
        return {"motifs": [_result("biopython", "motifs.json")]}

    if adapter == "biopython_entrez_search":
        _bio_email(parameters)
        _bio_choice(
            parameters,
            "database",
            {"pubmed", "nucleotide", "protein", "gene"},
            "pubmed",
        )
        term = str(parameters.get("term") or "").strip()
        if not term or len(term) > 500:
            raise AdapterError("term must be a non-empty search query (up to 500 characters).")
        retmax = int(parameters.get("retmax", 10))
        if retmax < 1 or retmax > 100:
            raise AdapterError("retmax must be between 1 and 100.")
        return {"results": [_result("biopython", "entrez_search.json")]}

    if adapter == "biopython_entrez_fetch":
        _bio_email(parameters)
        _bio_choice(parameters, "database", {"nucleotide", "protein"}, "nucleotide")
        accession = _bio_accession(parameters)
        output_format = _bio_choice(
            parameters, "output_format", {"genbank", "fasta"}, "genbank"
        )
        ext = "gb" if output_format == "genbank" else "fasta"
        return {"record": [_result("biopython", f"{accession}.{ext}")]}

    if adapter == "biopython_blast":
        _bio_email(parameters)
        _bio_choice(
            parameters,
            "program",
            {"blastn", "blastp", "blastx", "tblastn", "tblastx"},
            "blastn",
        )
        database = str(parameters.get("database", "nt") or "nt").strip()
        if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", database):
            raise AdapterError("database must be a valid NCBI BLAST database name.")
        max_hits = int(parameters.get("max_hits", 5))
        if max_hits < 1 or max_hits > 50:
            raise AdapterError("max_hits must be between 1 and 50.")
        query = _one(inputs, "query")
        _bio_seq_file(query)
        return {
            "hits": [
                _result("biopython", f"{_bio_stem(query)}_blast.json")
            ]
        }

    if adapter == "pydock_blastermaster":
        receptor = _one(inputs, "receptor")
        ligand = _one(inputs, "ligand")
        _pydock_receptor_file(receptor)
        _pydock_receptor_file(ligand)
        job_name = _pydock_name(
            parameters, "job_name", "setup", _PYDOCK_JOB_NAME_RE
        )
        _pydock_keep_het_tokens(parameters)
        prefix = ("pydock", job_name)
        return {
            "config": [_result(*prefix, "blastermaster_config.yaml")],
            "dockfiles": [
                _result(*prefix, "dockfiles", name) for name in _PYDOCK_DOCKFILES
            ],
            "visualization": [
                _result(*prefix, "visualization", name)
                for name in _PYDOCK_VISUALIZATION
            ],
        }

    if adapter == "pydock_ligand_build":
        output = _pydock_ligand_output(inputs, parameters)
        pH = float(parameters.get("pH", 7.4))
        if pH < 0 or pH > 14:
            raise AdapterError("pH must be between 0 and 14.")
        threads = int(parameters.get("threads", 1))
        if threads < 1 or threads > 16:
            raise AdapterError("threads must be between 1 and 16.")
        return {"ligand_library": [output]}

    if adapter == "pydock_dock":
        _pydock_dockfiles_dir(inputs)
        _pydock_ligands(_values(inputs, "ligands"))
        output_name = _pydock_name(
            parameters, "output_name", "docking_output", _PYDOCK_NAME_RE
        )
        engine = str(parameters.get("engine", "numba") or "numba")
        if engine not in {"numba", "fortran"}:
            raise AdapterError("engine must be numba or fortran.")
        threads = int(parameters.get("threads", 2))
        if threads < 1 or threads > 16:
            raise AdapterError("threads must be between 1 and 16.")
        prefix = ("pydock", output_name)
        return {
            "scores": [_result(*prefix, "scores.csv.gz")],
            "poses": [_result(*prefix, "poses.mol2.gz")],
            "progress": [_result(*prefix, "progress.tsv")],
        }

    if adapter == "pydock_score":
        _pydock_dockfiles_dir(inputs)
        _pydock_pose_file(_one(inputs, "pose"))
        db2 = _values(inputs, "db2")
        if len(db2) > 1:
            raise AdapterError("db2 slot requires exactly one path.")
        if db2:
            _pydock_ligands(db2)
        output_name = _pydock_name(
            parameters, "output_name", "scored_poses", _PYDOCK_NAME_RE
        )
        return {"scores": [_result("pydock", f"{output_name}.csv")]}

    if adapter == "pydock_zinc_query":
        hac_min = parameters.get("hac_min")
        hac_max = parameters.get("hac_max")
        if (hac_min is None) != (hac_max is None):
            raise AdapterError("hac_min and hac_max must be provided together.")
        if hac_min is not None and int(hac_min) > int(hac_max):
            raise AdapterError("hac_min must be less than or equal to hac_max.")
        logp_min = parameters.get("logp_min")
        logp_max = parameters.get("logp_max")
        if (logp_min is None) != (logp_max is None):
            raise AdapterError("logp_min and logp_max must be provided together.")
        if logp_min is not None and float(logp_min) > float(logp_max):
            raise AdapterError("logp_min must be less than or equal to logp_max.")
        fmt = str(parameters.get("format", "db2") or "db2")
        if fmt not in {"db2", "mol2", "sdf", "pdbqt"}:
            raise AdapterError("format must be db2, mol2, sdf, or pdbqt.")
        source = str(parameters.get("source", "aws") or "aws")
        if source not in {"aws", "https"}:
            raise AdapterError("source must be aws or https.")
        _pydock_charge_args(parameters)
        return {"bundles": [_result("pydock", "zinc_bundles.txt")]}

    if adapter == "protein_figure_render":
        structure = _one(inputs, "structure")
        _protein_figure_structure(structure)
        output_name = _protein_figure_name(parameters, "structure")
        _protein_figure_choice(parameters, "style", _PROTEIN_FIGURE_STYLES, "cartoon")
        _protein_figure_choice(
            parameters, "color_by", _PROTEIN_FIGURE_RENDER_COLORS, "chain"
        )
        _protein_figure_choice(
            parameters, "background", _PROTEIN_FIGURE_BACKGROUNDS, "white"
        )
        _protein_figure_selection(parameters, required=False)
        _protein_figure_dimensions(parameters)
        _protein_figure_transparency(parameters)
        return {"figure": [_result("protein_figure", f"{output_name}.png")]}

    if adapter == "protein_figure_highlight":
        structure = _one(inputs, "structure")
        _protein_figure_structure(structure)
        output_name = _protein_figure_name(parameters, "highlight")
        _protein_figure_choice(parameters, "style", _PROTEIN_FIGURE_STYLES, "cartoon")
        _protein_figure_choice(
            parameters, "color_by", _PROTEIN_FIGURE_HIGHLIGHT_COLORS, "chain"
        )
        _protein_figure_choice(
            parameters, "background", _PROTEIN_FIGURE_BACKGROUNDS, "white"
        )
        _protein_figure_choice(
            parameters, "highlight_color", _PROTEIN_FIGURE_ACCENTS, "red"
        )
        _protein_figure_selection(parameters, required=True)
        _protein_figure_dimensions(parameters)
        _protein_figure_transparency(parameters)
        _protein_figure_environment(parameters)
        return {"figure": [_result("protein_figure", f"{output_name}.png")]}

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

    if adapter in _SCRNA_QC_ADAPTERS:
        sample = _scrna_qc_sample(adapter, parameters, inputs)
        folder = ("single_cell_rna_qc", sample)
        return {
            "filtered": [_result(*folder, f"{sample}_filtered.h5ad")],
            "annotated": [_result(*folder, f"{sample}_with_qc.h5ad")],
            "qc_plots": [
                _result(*folder, "qc_metrics_before_filtering.png"),
                _result(*folder, "qc_filtering_thresholds.png"),
                _result(*folder, "qc_metrics_after_filtering.png"),
            ],
        }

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


def step_command(step) -> list[str]:
    """Return the argv executed for a run step, falling back for older rows."""
    recorded = getattr(step, "command", None) or []
    if recorded:
        return [str(part) for part in recorded]
    try:
        spec = build_command(
            step.tool_version.adapter,
            step.parameters or {},
            step.input_paths or {},
            step.outputs or {},
        )
    except Exception:  # noqa: BLE001 - historical rows may lack contract fields
        return []
    return [str(part) for part in spec.argv]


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

    if adapter == "biopython_convert":
        source = _one(inputs, "input")
        input_format = str(parameters.get("input_format", "auto") or "auto")
        output_format = str(parameters.get("output_format", "fasta") or "fasta")
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "convert",
                _container(source),
                _container(outputs["converted"][0]),
                input_format,
                output_format,
            ]
        )

    if adapter == "biopython_seq_utils":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "seq_utils",
                _container(outputs["metrics"][0]),
                *[_container(path) for path in _values(inputs, "sequences")],
            ]
        )

    if adapter == "biopython_translate":
        table = int(parameters.get("table", 1))
        cds = "1" if parameters.get("cds", False) else "0"
        to_stop = "1" if parameters.get("to_stop", False) else "0"
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "translate",
                str(table),
                cds,
                to_stop,
                _container(outputs["proteins"][0]),
                *[_container(path) for path in _values(inputs, "sequences")],
            ]
        )

    if adapter == "biopython_align":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "align",
                str(parameters.get("mode", "global")),
                str(parameters.get("match_score", 1.0)),
                str(parameters.get("mismatch_score", 0.0)),
                str(parameters.get("gap_score", -1.0)),
                _container(_one(inputs, "query")),
                _container(_one(inputs, "target")),
                _container(outputs["alignment"][0]),
            ]
        )

    if adapter == "biopython_tree":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "tree",
                str(parameters.get("input_format", "fasta")),
                str(parameters.get("method", "nj")),
                str(parameters.get("model", "identity")),
                _container(_one(inputs, "alignment")),
                _container(outputs["tree_newick"][0]),
                _container(outputs["tree_ascii"][0]),
            ]
        )

    if adapter == "biopython_tree_report":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "tree_report",
                str(parameters.get("format", "newick")),
                str(parameters.get("taxon_a") or ""),
                str(parameters.get("taxon_b") or ""),
                _container(_one(inputs, "tree")),
                _container(outputs["report"][0]),
            ]
        )

    if adapter == "biopython_protein_properties":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "protein_properties",
                _container(outputs["properties"][0]),
                *[_container(path) for path in _values(inputs, "sequences")],
            ]
        )

    if adapter == "biopython_tree_compare":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "tree_compare",
                "1" if parameters.get("rooted", False) else "0",
                _container(_one(inputs, "tree_a")),
                _container(_one(inputs, "tree_b")),
                _container(outputs["comparison"][0]),
            ]
        )

    if adapter == "biopython_consensus_tree":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "consensus_tree",
                "1" if parameters.get("rooted", False) else "0",
                str(parameters.get("min_support_percent", 50)),
                _container(outputs["tree_newick"][0]),
                _container(outputs["tree_ascii"][0]),
                _container(outputs["report"][0]),
                *[_container(path) for path in _values(inputs, "trees")],
            ]
        )

    if adapter == "biopython_codon_usage":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "codon_usage",
                str(int(parameters.get("table", 1))),
                _container(outputs["usage"][0]),
                *[_container(path) for path in _values(inputs, "sequences")],
            ]
        )

    if adapter == "biopython_contacts":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "contacts",
                *_bio_contacts(parameters),
                str(parameters.get("distance", 5)),
                _container(_one(inputs, "structure")),
                _container(outputs["contacts"][0]),
            ]
        )

    if adapter == "biopython_pdb":
        chain = str(parameters.get("chain") or "").strip()
        residue_a = parameters.get("residue_a")
        residue_b = parameters.get("residue_b")
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "pdb",
                chain,
                "" if residue_a is None else str(int(residue_a)),
                "" if residue_b is None else str(int(residue_b)),
                _container(_one(inputs, "structure")),
                _container(outputs["report"][0]),
            ]
        )

    if adapter == "biopython_restriction":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "restriction",
                _bio_enzymes(parameters),
                _container(outputs["sites"][0]),
                *[_container(path) for path in _values(inputs, "sequences")],
            ]
        )

    if adapter == "biopython_motifs":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "motifs",
                _container(outputs["motifs"][0]),
                *[_container(path) for path in _values(inputs, "sequences")],
            ]
        )

    if adapter == "biopython_entrez_search":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "entrez_search",
                _bio_email(parameters),
                str(parameters.get("database", "pubmed")),
                str(parameters.get("term") or "").strip(),
                str(int(parameters.get("retmax", 10))),
                _container(outputs["results"][0]),
            ]
        )

    if adapter == "biopython_entrez_fetch":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "entrez_fetch",
                _bio_email(parameters),
                str(parameters.get("database", "nucleotide")),
                _bio_accession(parameters),
                str(parameters.get("output_format", "genbank")),
                _container(outputs["record"][0]),
            ]
        )

    if adapter == "biopython_blast":
        return CommandSpec(
            [
                "/biopython/bin/python",
                "-c",
                BIOPYTHON_OPERATION_SCRIPT,
                "blast",
                _bio_email(parameters),
                str(parameters.get("program", "blastn")),
                str(parameters.get("database", "nt") or "nt").strip(),
                str(int(parameters.get("max_hits", 5))),
                "1" if parameters.get("fetch_hits", False) else "0",
                _container(_one(inputs, "query")),
                _container(outputs["hits"][0]),
            ]
        )

    if adapter == "pydock_blastermaster":
        receptor = _one(inputs, "receptor")
        ligand = _one(inputs, "ligand")
        job_name = _pydock_name(
            parameters, "job_name", "setup", _PYDOCK_JOB_NAME_RE
        )
        job_dir = _result("pydock", job_name)
        argv = [
            "pydock",
            "blastermaster",
            "run",
            _container(job_dir),
            "--rec",
            _container(receptor),
            "--lig",
            _container(ligand),
        ]
        if not bool(parameters.get("clean", True)):
            argv.append("--no-clean")
        tokens = _pydock_keep_het_tokens(parameters)
        if tokens:
            argv.extend(["--keep-het", *tokens])
        return CommandSpec(argv)

    if adapter == "pydock_ligand_build":
        kind, value = _pydock_ligand_source(inputs, parameters)
        source = _container(value) if kind == "file" else value
        argv = [
            "pydock",
            "ligand",
            "build",
            source,
            "-o",
            _container(outputs["ligand_library"][0]),
            "--pH",
            str(parameters.get("pH", 7.4)),
            "-j",
            str(int(parameters.get("threads", 1))),
        ]
        if bool(parameters.get("as_is", False)):
            argv.append("--as-is")
        if parameters.get("name"):
            argv.extend(
                ["--name", _pydock_name(parameters, "name", "ligands", _PYDOCK_NAME_RE)]
            )
        return CommandSpec(argv)

    if adapter == "pydock_dock":
        dockfiles_dir = _pydock_dockfiles_dir(inputs)
        ligands = _pydock_ligands(_values(inputs, "ligands"))
        out_dir = outputs["scores"][0].rsplit("/", 1)[0]
        engine = str(parameters.get("engine", "numba") or "numba")
        argv = [
            "pydock",
            "dock",
            _container(dockfiles_dir),
            *[_container(path) for path in ligands],
            "-o",
            _container(out_dir),
            "-j",
            str(int(parameters.get("threads", 2))),
            "--engine",
            engine,
        ]
        return CommandSpec(argv)

    if adapter == "pydock_score":
        dockfiles_dir = _pydock_dockfiles_dir(inputs)
        pose = _one(inputs, "pose")
        argv = [
            "pydock",
            "score",
            _container(dockfiles_dir),
            _container(pose),
        ]
        db2 = _values(inputs, "db2")
        if db2:
            argv.extend(["--db2", _container(db2[0])])
        argv.extend(["-o", _container(outputs["scores"][0])])
        return CommandSpec(argv)

    if adapter == "pydock_zinc_query":
        fmt = str(parameters.get("format", "db2") or "db2")
        source = str(parameters.get("source", "aws") or "aws")
        argv = ["pydock", "zinc", "query"]
        if bool(parameters.get("in_stock", True)):
            argv.append("--in-stock")
        if parameters.get("hac_min") is not None:
            argv.extend(
                [
                    "--hac",
                    str(int(parameters["hac_min"])),
                    str(int(parameters["hac_max"])),
                ]
            )
        if parameters.get("logp_min") is not None:
            argv.extend(
                [
                    "--logp",
                    str(parameters["logp_min"]),
                    str(parameters["logp_max"]),
                ]
            )
        argv.extend(_pydock_charge_args(parameters))
        argv.extend(["--format", fmt, "--source", source])
        if bool(parameters.get("refresh", False)):
            argv.append("--refresh")
        argv.extend(["-o", _container(outputs["bundles"][0])])
        return CommandSpec(argv)

    if adapter in _PROTEIN_FIGURE_ADAPTERS:
        structure = _one(inputs, "structure")
        output = outputs["figure"][0]
        style = _protein_figure_choice(
            parameters, "style", _PROTEIN_FIGURE_STYLES, "cartoon"
        )
        colors = (
            _PROTEIN_FIGURE_RENDER_COLORS
            if adapter == "protein_figure_render"
            else _PROTEIN_FIGURE_HIGHLIGHT_COLORS
        )
        color_by = _protein_figure_choice(parameters, "color_by", colors, "chain")
        background = _protein_figure_choice(
            parameters, "background", _PROTEIN_FIGURE_BACKGROUNDS, "white"
        )
        width, height, dpi = _protein_figure_dimensions(parameters)
        transparency = _protein_figure_transparency(parameters)
        if adapter == "protein_figure_highlight":
            kind = "highlight"
            base_selection = ""
            highlight_selection = _protein_figure_selection(parameters, required=True)
            highlight_color = _protein_figure_choice(
                parameters, "highlight_color", _PROTEIN_FIGURE_ACCENTS, "red"
            )
            environment = str(_protein_figure_environment(parameters))
        else:
            kind = "render"
            base_selection = _protein_figure_selection(parameters, required=False)
            highlight_selection = ""
            highlight_color = "red"
            environment = "0"
        return CommandSpec(
            [
                "protein-figure",
                "python",
                "-c",
                PROTEIN_FIGURE_SCRIPT,
                kind,
                _container(structure),
                _container(output),
                style,
                color_by,
                background,
                base_selection,
                str(width),
                str(height),
                str(dpi),
                str(transparency),
                highlight_selection,
                highlight_color,
                environment,
            ]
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

    if adapter in _SCRNA_QC_ADAPTERS:
        script = Path(__file__).parent / "scrna_qc_scripts" / "run_qc.py"
        argv = ["/opt/scrna-qc/bin/python3", "-c", script.read_text(encoding="utf-8")]
        if adapter == "scrna_qc_h5":
            argv.extend(["--input", _container(_one(inputs, "counts"))])
        else:
            for slot in ("features", "barcodes", "matrix"):
                argv.extend([f"--{slot}", _container(_one(inputs, slot))])
        filtered = outputs["filtered"][0]
        argv.extend(["--sample", _scrna_qc_sample(adapter, parameters, inputs)])
        argv.extend(["--output-dir", _container(filtered.rsplit("/", 1)[0])])
        for key, default in (
            ("mad_counts", 5),
            ("mad_genes", 5),
            ("mad_mt", 3),
            ("mt_threshold", 8),
            ("min_cells", 20),
            ("mt_pattern", "mt-,MT-"),
        ):
            argv.extend([f"--{key.replace('_', '-')}", str(parameters.get(key, default))])
        return CommandSpec(argv)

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


BIOPYTHON_OPERATION_SCRIPT = r"""
import gzip
import io
import json
import os
import sys
from collections import Counter

from Bio import Align, AlignIO, Entrez, Phylo, Restriction, SeqIO, motifs
from Bio.Blast import NCBIWWW, NCBIXML
from Bio.Data import CodonTable
from Bio.PDB import MMCIFParser, NeighborSearch, PDBParser
from Bio.Phylo.TreeConstruction import DistanceCalculator, DistanceTreeConstructor
from Bio.SeqRecord import SeqRecord
from Bio.SeqUtils import MeltingTemp, gc_fraction, molecular_weight
from Bio.SeqUtils.ProtParam import ProteinAnalysis

_NUCLEOTIDE = set("ACGTUNRYSWKMBDHV.-")
_AMINO_ACIDS = set("ACDEFGHIKLMNPQRSTVWY")
_MAX_LISTED_GROUPS = 100
# The PDB reports atoms of different residues closer than this, unless bonded.
_TOO_CLOSE = 2.2
# Metals bind closer than that, but not this close.
_TOO_CLOSE_TO_METAL = 1.7
# Covalent radii. Elements that are not here are metals.
_BOND_RADII = {
    "BE": 0.96, "B": 0.84, "C": 0.76, "N": 0.71, "O": 0.66, "F": 0.57, "SI": 1.11, "P": 1.07,
    "S": 1.05, "CL": 1.02, "SE": 1.20, "BR": 1.20, "I": 1.39,
}
_WATERS = {"HOH", "WAT", "DOD", "H2O", "SOL", "TIP", "TIP3"}
_EXT_FORMATS = {
    ".fasta": "fasta",
    ".fa": "fasta",
    ".fna": "fasta",
    ".faa": "fasta",
    ".fas": "fasta",
    ".ffn": "fasta",
    ".frn": "fasta",
    ".fastq": "fastq",
    ".fq": "fastq",
    ".gb": "genbank",
    ".gbk": "genbank",
    ".genbank": "genbank",
    ".embl": "embl",
    ".aln": "clustal",
    ".clustal": "clustal",
    ".phy": "phylip",
    ".phylip": "phylip",
    ".nex": "nexus",
    ".nexus": "nexus",
    ".nwk": "newick",
    ".newick": "newick",
}


def open_text(path):
    if path.lower().endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8")
    return open(path, "r", encoding="utf-8")


def detect_format(path):
    name = os.path.basename(path)
    if name.lower().endswith(".gz"):
        name = name[:-3]
    ext = os.path.splitext(name)[1].lower()
    if ext in _EXT_FORMATS:
        return _EXT_FORMATS[ext]
    with open_text(path) as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(">"):
                return "fasta"
            if line.startswith("@"):
                return "fastq"
            if line.startswith("LOCUS"):
                return "genbank"
            if line.startswith("ID "):
                return "embl"
            if line.startswith("CLUSTAL"):
                return "clustal"
            if line.startswith("#NEXUS"):
                return "nexus"
            break
    return "fasta"


def parse_records(path, fmt=None):
    fmt = fmt or detect_format(path)
    with open_text(path) as handle:
        for record in SeqIO.parse(handle, fmt):
            yield record


def first_record(path):
    for record in parse_records(path):
        return record
    raise ValueError("no sequences found in " + os.path.basename(path))


def ensure_molecule_type(record):
    if "molecule_type" not in record.annotations:
        letters = {c for c in str(record.seq).upper() if c not in ".-*"}
        is_protein = bool(letters - _NUCLEOTIDE)
        record.annotations["molecule_type"] = "protein" if is_protein else "DNA"
    return record


def write_json(path, payload):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)


def write_text(path, text):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def op_convert(args):
    input_path, output_path, input_format, output_format = args
    fmt = detect_format(input_path) if input_format == "auto" else input_format
    parent = os.path.dirname(output_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    records = (ensure_molecule_type(record) for record in parse_records(input_path, fmt))
    with open(output_path, "w", encoding="utf-8") as handle:
        SeqIO.write(records, handle, output_format)


def op_seq_utils(args):
    output_path, input_paths = args[0], args[1:]
    files = []
    record_count = 0
    for path in input_paths:
        fmt = detect_format(path)
        records = []
        for record in parse_records(path, fmt):
            seq = record.seq
            letters = {c for c in str(seq).upper() if c not in ".-*"}
            is_protein = bool(letters - _NUCLEOTIDE)
            metrics = {
                "id": record.id,
                "description": record.description,
                "length": len(seq),
                "molecule_type": "protein" if is_protein else "dna",
                "gc_fraction": None,
                "molecular_weight_g_mol": None,
                "melting_temperature_c": None,
            }
            try:
                metrics["gc_fraction"] = (
                    None if is_protein else round(float(gc_fraction(seq)), 6)
                )
                metrics["molecular_weight_g_mol"] = round(
                    float(
                        molecular_weight(
                            seq, seq_type="protein" if is_protein else "DNA"
                        )
                    ),
                    3,
                )
                if not is_protein and 1 < len(seq) <= 200:
                    metrics["melting_temperature_c"] = round(
                        float(MeltingTemp.Tm_NN(seq)), 2
                    )
            except Exception:
                pass
            records.append(metrics)
            record_count += 1
        files.append(
            {
                "name": os.path.basename(path),
                "format": fmt,
                "records": records,
            }
        )
    write_json(output_path, {"files": files, "record_count": record_count})


def op_translate(args):
    table = int(args[0])
    cds = args[1] == "1"
    to_stop = args[2] == "1"
    output_path, input_paths = args[3], args[4:]
    proteins = []
    for path in input_paths:
        for record in parse_records(path):
            peptide = record.seq.translate(table=table, cds=cds, to_stop=to_stop)
            proteins.append(
                SeqRecord(
                    peptide,
                    id=record.id,
                    name=record.name,
                    description=record.description,
                )
            )
    parent = os.path.dirname(output_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as handle:
        SeqIO.write(proteins, handle, "fasta")


def op_align(args):
    mode = args[0]
    match = float(args[1])
    mismatch = float(args[2])
    gap = float(args[3])
    query_path, target_path, output_path = args[4], args[5], args[6]
    query = first_record(query_path)
    target = first_record(target_path)
    aligner = Align.PairwiseAligner()
    aligner.mode = mode
    aligner.match_score = match
    aligner.mismatch_score = mismatch
    aligner.gap_score = gap
    alignments = aligner.align(str(query.seq), str(target.seq))
    first = alignments[0]
    write_json(
        output_path,
        {
            "query_id": query.id,
            "target_id": target.id,
            "mode": mode,
            "score": float(first.score),
            "alignment": str(first),
        },
    )


def op_tree(args):
    input_format = args[0]
    method = args[1]
    model = args[2]
    alignment_path, newick_path, ascii_path = args[3], args[4], args[5]
    with open_text(alignment_path) as handle:
        alignment = AlignIO.read(handle, input_format)
    if len(alignment) < 2:
        raise ValueError("alignment needs at least two sequences")
    calculator = DistanceCalculator(model)
    distance_matrix = calculator.get_distance(alignment)
    constructor = DistanceTreeConstructor()
    tree = getattr(constructor, method)(distance_matrix)
    parent = os.path.dirname(newick_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(newick_path, "w", encoding="utf-8") as handle:
        Phylo.write(tree, handle, "newick")
    with open(ascii_path, "w", encoding="utf-8") as handle:
        Phylo.draw_ascii(tree, file=handle)


def op_tree_report(args):
    fmt = args[0]
    taxon_a = args[1]
    taxon_b = args[2]
    tree_path, output_path = args[3], args[4]
    with open_text(tree_path) as handle:
        tree = Phylo.read(handle, fmt)
    taxa = [str(terminal.name or "") for terminal in tree.get_terminals()]
    report = {
        "format": fmt,
        "taxon_count": len(taxa),
        "terminal_taxa": taxa,
        "total_branch_length": float(tree.total_branch_length()),
        "distance": None,
    }
    if taxon_a and taxon_b:
        report["distance"] = {
            "taxon_a": taxon_a,
            "taxon_b": taxon_b,
            "value": float(tree.distance(taxon_a, taxon_b)),
        }
    write_json(output_path, report)


def protein_problem(seq):
    if not seq:
        return "empty sequence"
    # A, C, G, T and N are also amino acids, so DNA would give wrong values
    # instead of an error.
    bases = sum(seq.count(base) for base in "ACGTUN")
    if len(seq) >= 10 and len(set(seq)) >= 3 and bases >= 0.9 * len(seq):
        return "looks like DNA or RNA; translate it to protein first"
    unknown = sorted(set(seq) - _AMINO_ACIDS)
    if unknown:
        found = ", ".join(letter + " x" + str(seq.count(letter)) for letter in unknown)
        return "has letters that are not one of the 20 amino acids: " + found
    return None


def op_protein_properties(args):
    output_path, input_paths = args[0], args[1:]
    files = []
    record_count = 0
    calculated_count = 0
    problem = "no sequences found"
    for path in input_paths:
        fmt = detect_format(path)
        records = []
        for record in parse_records(path, fmt):
            # Gaps and a final stop codon are not residues.
            seq = str(record.seq).upper().replace("-", "").replace(".", "")
            seq = seq.removesuffix("*")
            entry = {
                "id": record.id,
                "description": record.description,
                "length": len(seq),
                "problem": protein_problem(seq),
                "properties": None,
            }
            if entry["problem"]:
                problem = record.id + " " + entry["problem"]
            else:
                protein = ProteinAnalysis(seq)
                instability = protein.instability_index()
                reduced, cystines = protein.molar_extinction_coefficient()
                entry["properties"] = {
                    "molecular_weight_g_mol": round(protein.molecular_weight(), 3),
                    "isoelectric_point": round(protein.isoelectric_point(), 2),
                    "charge_at_ph_7": round(protein.charge_at_pH(7.0), 2),
                    "instability_index": round(instability, 2),
                    "predicted_stable": instability < 40,
                    "gravy_hydrophobicity": round(protein.gravy(), 3),
                    "aromaticity": round(protein.aromaticity(), 3),
                    "extinction_coefficient_280nm": {
                        "reduced_cysteines": reduced,
                        "disulfide_bonds": cystines,
                    },
                    "amino_acid_counts": protein.count_amino_acids(),
                }
                calculated_count += 1
            records.append(entry)
            record_count += 1
        files.append(
            {"name": os.path.basename(path), "format": fmt, "records": records}
        )
    if not calculated_count:
        raise ValueError("no protein properties could be calculated: " + problem)
    write_json(
        output_path,
        {
            "files": files,
            "record_count": record_count,
            "calculated_count": calculated_count,
        },
    )


def tree_format(path):
    with open_text(path) as handle:
        first = next((line.strip() for line in handle if line.strip()), "")
    if first.upper().startswith("#NEXUS"):
        return "nexus"
    return "phyloxml" if first.startswith("<") else "newick"


def taxon_name(clade):
    # Biopython keeps the quotes around names in NEXUS files.
    name = str(clade.name or "").strip()
    if len(name) > 2 and name[0] == name[-1] == "'":
        name = name[1:-1].replace("''", "'").strip()
    return name


def describe_tree(tree, name, fmt):
    # Parents come before their children. No recursion, so deep trees work.
    clades, pending = [], [tree.root]
    while pending:
        clade = pending.pop()
        clades.append(clade)
        pending.extend(clade.clades)
    taxa = [taxon_name(clade) for clade in clades if not clade.clades]
    if "" in taxa:
        raise ValueError(name + " has a tip without a name")
    repeated = sorted(taxon for taxon, times in Counter(taxa).items() if times > 1)
    if repeated:
        raise ValueError(name + " has repeated taxon names: " + ", ".join(repeated[:5]))
    return {"name": name, "format": fmt, "clades": clades, "taxa": set(taxa)}


def read_tree(path):
    name, fmt = os.path.basename(path), tree_format(path)
    with open_text(path) as handle:
        try:
            tree = Phylo.read(handle, fmt)
        except Exception as exc:
            raise ValueError(
                "could not read " + name + " as one " + fmt + " tree: " + str(exc)
            ) from exc
    return describe_tree(tree, name, fmt)


def read_trees(path):
    name, fmt = os.path.basename(path), tree_format(path)
    with open_text(path) as handle:
        trees = Phylo.parse(handle, fmt)
        for number in range(1, sys.maxsize):
            try:
                tree = next(trees, None)
            except Exception as exc:
                raise ValueError(
                    "could not read " + name + " as " + fmt + " trees: " + str(exc)
                ) from exc
            if tree is None:
                return
            yield describe_tree(tree, name + " tree " + str(number), fmt)


def tree_branches(tree, shared, rooted):
    # Each branch is the group of shared taxa on one side of it, kept as the bits
    # of one integer, with its length (None when the tree has no lengths).
    bits = {taxon: 1 << index for index, taxon in enumerate(shared)}
    everyone = (1 << len(shared)) - 1
    members = {}
    branches = {}
    for clade in reversed(tree["clades"]):
        if clade.clades:
            group = 0
            for child in clade.clades:
                group |= members[id(child)]
        else:
            group = bits.get(taxon_name(clade), 0)
        members[id(clade)] = group
        if clade is tree["clades"][0]:
            break
        # Without a root, keep the side that does not have the first taxon.
        if not rooted and group & 1:
            group ^= everyone
        length = branches.get(group)
        if clade.branch_length is not None:
            length = (length or 0.0) + float(clade.branch_length)
        branches[group] = length
    return branches


def is_informative(group, taxon_count, rooted):
    # Every tree has the other groups: single taxa, or all of them but one.
    return 2 <= group.bit_count() <= taxon_count - (1 if rooted else 2)


def tree_groups(tree, shared, rooted):
    return {
        group
        for group in tree_branches(tree, shared, rooted)
        if is_informative(group, len(shared), rooted)
    }


def group_taxa(group, shared, rooted):
    inside = [taxon for index, taxon in enumerate(shared) if group >> index & 1]
    if not rooted and 2 * len(inside) > len(shared):
        return [taxon for index, taxon in enumerate(shared) if not group >> index & 1]
    return inside


def op_tree_compare(args):
    rooted = args[0] == "1"
    output_path = args[3]
    tree_a, tree_b = read_tree(args[1]), read_tree(args[2])
    shared = sorted(tree_a["taxa"] & tree_b["taxa"])
    needed = 3 if rooted else 4
    if len(shared) < needed:
        raise ValueError(
            "the trees share " + str(len(shared)) + " taxa, and comparing them needs "
            + "at least " + str(needed) + ". Taxon names must match exactly."
        )
    groups_a = tree_groups(tree_a, shared, rooted)
    groups_b = tree_groups(tree_b, shared, rooted)

    def listed(groups):
        names = [group_taxa(group, shared, rooted) for group in groups]
        return sorted(names, key=lambda item: (len(item), item))[:_MAX_LISTED_GROUPS]

    def summary(tree, groups):
        return {
            "name": tree["name"],
            "format": tree["format"],
            "taxon_count": len(tree["taxa"]),
            "group_count": len(groups),
        }

    distance = len(groups_a ^ groups_b)
    largest = len(groups_a) + len(groups_b)
    write_json(
        output_path,
        {
            "tree_a": summary(tree_a, groups_a),
            "tree_b": summary(tree_b, groups_b),
            "rooted": rooted,
            "same_topology": distance == 0,
            "robinson_foulds": distance,
            "max_robinson_foulds": largest,
            "normalized_robinson_foulds": round(distance / largest, 6) if largest else 0.0,
            "shared_group_count": len(groups_a & groups_b),
            "groups_only_in_a_count": len(groups_a - groups_b),
            "groups_only_in_b_count": len(groups_b - groups_a),
            "max_groups_listed": _MAX_LISTED_GROUPS,
            "groups_only_in_a": listed(groups_a - groups_b),
            "groups_only_in_b": listed(groups_b - groups_a),
            "shared_taxa": shared,
            "taxa_only_in_a": sorted(tree_a["taxa"] - tree_b["taxa"]),
            "taxa_only_in_b": sorted(tree_b["taxa"] - tree_a["taxa"]),
        },
    )


def newick_label(name):
    if any(character in " \t()[]':;," for character in name):
        return "'" + name.replace("'", "''") + "'"
    return name


def op_consensus_tree(args):
    rooted = args[0] == "1"
    min_support = float(args[1])
    newick_path, ascii_path, report_path, input_paths = args[2], args[3], args[4], args[5:]
    shared = None
    counts, lengths = Counter(), {}
    files = []
    for path in input_paths:
        in_file = 0
        for tree in read_trees(path):
            in_file += 1
            if shared is None:
                shared = sorted(tree["taxa"])
            if tree["taxa"] != set(shared):
                different = sorted(tree["taxa"] ^ set(shared))
                raise ValueError(
                    "all trees need the same taxa, but " + tree["name"]
                    + " differs from the first tree in: " + ", ".join(different[:5])
                )
            for group, length in tree_branches(tree, shared, rooted).items():
                counts[group] += 1
                if length is not None:
                    lengths.setdefault(group, []).append(length)
        files.append({"name": os.path.basename(path), "trees": in_file})
    total = sum(item["trees"] for item in files)
    if total < 2:
        raise ValueError("a consensus needs at least 2 trees, and there is " + str(total))
    needed = 3 if rooted else 4
    if len(shared) < needed:
        raise ValueError("the trees need at least " + str(needed) + " taxa")

    groups = [g for g in counts if is_informative(g, len(shared), rooted)]
    groups.sort(key=lambda g: (-counts[g], g.bit_count(), g))
    # Groups in more than half of the trees can never contradict each other.
    accepted = {
        g for g in groups
        if 2 * counts[g] > total and 100 * counts[g] >= min_support * total
    }

    def support(group):
        return round(100 * counts[group] / total, 1)

    def branch(group):
        found = lengths.get(group)
        return ":" + format(sum(found) / len(found), ".6g") if found else ""

    # Join the groups from the smallest to the largest.
    everyone = (1 << len(shared)) - 1
    top = []
    for index, taxon in enumerate(shared):
        tip = 1 << index
        side = tip ^ everyone if tip == 1 and not rooted else tip
        top.append((tip, newick_label(taxon) + branch(side)))
    for group in sorted(accepted, key=int.bit_count):
        inside = [text for member, text in top if member & group]
        top = [item for item in top if not item[0] & group]
        label = format(support(group), "g")
        top.append((group, "(" + ",".join(inside) + ")" + label + branch(group)))
    newick = "(" + ",".join(text for _, text in top) + ");"
    write_text(newick_path, newick + "\n")

    depth = deepest = 0
    for character in newick:
        depth += (character == "(") - (character == ")")
        deepest = max(deepest, depth)
    if deepest > 200:
        write_text(ascii_path, "This tree has too many levels to draw as text.\n")
    else:
        # Biopython cannot read the doubled quotes that stand for an apostrophe.
        drawing = Phylo.read(io.StringIO(newick.replace("''", "\u2019")), "newick")
        with open(ascii_path, "w", encoding="utf-8") as handle:
            Phylo.draw_ascii(drawing, file=handle)

    def listed(chosen):
        return [
            {
                "taxa": group_taxa(group, shared, rooted),
                "trees": counts[group],
                "support_percent": support(group),
            }
            for group in chosen[:_MAX_LISTED_GROUPS]
        ]

    left_out = [g for g in groups if g not in accepted]
    write_json(
        report_path,
        {
            "files": files,
            "tree_count": total,
            "taxa": shared,
            "rooted": rooted,
            "min_support_percent": min_support,
            "consensus_group_count": len(accepted),
            "left_out_group_count": len(left_out),
            "max_groups_listed": _MAX_LISTED_GROUPS,
            "consensus_groups": listed([g for g in groups if g in accepted]),
            "left_out_groups": listed(left_out),
        },
    )


def coding_sequences(path, fmt):
    # Yields a name, the sequence, and the genetic code that the file gives, if any.
    for record in parse_records(path, fmt):
        if fmt not in ("genbank", "embl"):
            yield record.id, str(record.seq), None
            continue
        features = [f for f in record.features if f.type == "CDS"]
        if not features:
            yield record.id, None, None
        for number, feature in enumerate(features, 1):
            notes = feature.qualifiers
            name = record.id + "_cds" + str(number)
            for key in ("locus_tag", "gene", "protein_id"):
                if notes.get(key):
                    name = notes[key][0]
                    break
            seq = str(feature.extract(record.seq))[int(notes.get("codon_start", "1")[0]) - 1 :]
            # The file gives the frame, so 1 or 2 bases left at the end are a partial
            # codon, such as the stop codons of many mitochondrial genes.
            seq = seq[: len(seq) - len(seq) % 3]
            yield name, seq, as_int(notes.get("transl_table", "1")[0])


def coding_problem(seq, table, own_table):
    if seq is None:
        return "has no CDS features, which say where the coding sequences are"
    if not seq:
        return "empty sequence"
    unknown = sorted(set(seq) - set("ACGTRYSWKMBDHVN"))
    if unknown:
        return "has letters that are not DNA or RNA: " + " ".join(unknown[:5])
    if own_table and own_table != table.id:
        other = CodonTable.unambiguous_dna_by_id.get(own_table)
        if other is None or other.forward_table != table.forward_table:
            return "uses genetic code table " + str(own_table)
    if len(seq) % 3:
        return "length is not a multiple of 3, so it is not a complete coding sequence"
    stops = sum(
        1 for start in range(0, len(seq) - 3, 3)
        if seq[start : start + 3] in table.stop_codons
        and seq[start : start + 3] not in table.forward_table
    )
    if stops:
        return (
            "has " + str(stops) + " stop codon(s) before the end; check the reading "
            "frame and the genetic code table"
        )
    return None


def op_codon_usage(args):
    output_path, input_paths = args[1], args[2:]
    table = CodonTable.unambiguous_dna_by_id.get(int(args[0]))
    if table is None:
        raise ValueError("there is no NCBI genetic code table " + args[0])
    counts = Counter()
    files = []
    sequence_count = counted_count = 0
    problem = "no sequences found"
    for path in input_paths:
        fmt = detect_format(path)
        sequences = []
        for name, seq, own_table in coding_sequences(path, fmt):
            if seq is not None:
                seq = seq.upper().replace("U", "T").replace("-", "").replace(".", "")
            entry = {
                "id": name,
                "codons": len(seq or "") // 3,
                "problem": coding_problem(seq, table, own_table),
            }
            sequence_count += 1
            if entry["problem"]:
                problem = name + " " + entry["problem"]
            else:
                counts.update(seq[i : i + 3] for i in range(0, len(seq), 3))
                counted_count += 1
            sequences.append(entry)
        files.append(
            {"name": os.path.basename(path), "format": fmt, "sequences": sequences}
        )
    meaning = {
        first + second + third: table.forward_table.get(first + second + third, "*")
        for first in "TCAG" for second in "TCAG" for third in "TCAG"
    }
    total = sum(counts[codon] for codon in meaning)
    if not total:
        raise ValueError("no codons could be counted: " + problem)
    amino_acids = Counter()
    for codon, amino_acid in meaning.items():
        amino_acids[amino_acid] += counts[codon]
    choices = Counter(meaning.values())
    codons = []
    for codon, amino_acid in sorted(meaning.items(), key=lambda item: (item[1], item[0])):
        used = amino_acids[amino_acid]
        share = counts[codon] / used if used else None
        codons.append(
            {
                "codon": codon,
                "amino_acid": amino_acid,
                "count": counts[codon],
                "per_thousand": round(1000 * counts[codon] / total, 2),
                "fraction": None if share is None else round(share, 4),
                "rscu": None if share is None else round(share * choices[amino_acid], 3),
            }
        )
    write_json(
        output_path,
        {
            "genetic_code_table": table.id,
            "genetic_code_name": table.names[0],
            "sequence_count": sequence_count,
            "counted_count": counted_count,
            "codon_count": total,
            "ambiguous_codon_count": sum(counts.values()) - total,
            "codons": codons,
            "files": files,
        },
    )


def read_structure(path):
    name = os.path.basename(path)
    lower = name[:-3].lower() if name.lower().endswith(".gz") else name.lower()
    is_cif = lower.endswith((".cif", ".mmcif"))
    parser = MMCIFParser(QUIET=True) if is_cif else PDBParser(QUIET=True)
    with open_text(path) as handle:
        structure = parser.get_structure("structure", handle)
    models = list(structure.get_models())
    if not models:
        raise ValueError("structure contains no models")
    return name, is_cif, models


class AtomFinder:
    # Finds the residues near some atoms. Hydrogens are ignored, because most
    # structures do not have them.
    def __init__(self, residues):
        self.owners = {}
        atoms = []
        for residue in residues:
            for atom in residue.get_atoms():
                if atom.element not in ("H", "D"):
                    self.owners[id(atom)] = residue
                    atoms.append(atom)
        self.search = NeighborSearch(atoms) if atoms else None

    def near(self, residue, distance):
        closest = {}
        for atom in residue.get_atoms():
            if atom.element in ("H", "D") or self.search is None:
                continue
            for other in self.search.search(atom.coord, distance):
                owner = self.owners[id(other)]
                gap = float(atom - other)
                if owner is not residue and (
                    id(owner) not in closest or gap < closest[id(owner)][0]
                ):
                    closest[id(owner)] = (gap, owner, atom, other)
        return sorted(closest.values(), key=lambda item: item[0])

    def is_in_chain(self, residue):
        # Modified residues such as selenomethionine are marked like ligands, but
        # they are bonded to the next residue of the protein or nucleic acid.
        for mine, theirs in (("N", "C"), ("C", "N"), ("P", "O3'"), ("O3'", "P")):
            if mine in residue:
                for other in self.search.search(residue[mine].coord, 2.0):
                    if other.name == theirs and self.owners[id(other)] is not residue:
                        return True
        return False


def is_too_close(gap, atom, other):
    # Alternative positions overlap because they are never there together. Some
    # files only show it in the occupancy: two halves, for example.
    alternatives = {item.get_altloc().strip() for item in (atom, other)} - {""}
    if len(alternatives) == 2 or (atom.occupancy or 1) + (other.occupancy or 1) <= 1:
        return False
    elements = [str(item.element).upper() for item in (atom, other)]
    if not all(element in _BOND_RADII for element in elements):
        return gap < _TOO_CLOSE_TO_METAL
    if gap >= _TOO_CLOSE:
        return False
    # Between residues, two N or O atoms do not bond to each other.
    if set(elements) <= {"N", "O"}:
        return True
    bond = sum(_BOND_RADII[element] for element in elements)
    return not bond - 0.3 <= gap <= bond + 0.45


def residue_label(residue):
    return {
        "chain": str(residue.get_parent().id),
        "name": residue.resname.strip(),
        "number": residue.id[1],
        "insertion_code": residue.id[2].strip(),
    }


def op_contacts(args):
    ligand_name, chain_a, chain_b = args[0].upper(), args[1], args[2]
    distance = float(args[3])
    name, is_cif, models = read_structure(args[4])
    residues = []
    for residue in models[0].get_residues():
        if residue.is_disordered() == 2:
            residue = residue.disordered_get()
        if residue.id[0] != "W" and residue.resname.strip() not in _WATERS:
            residues.append(residue)
    everything = AtomFinder(residues)
    ligands = [
        r for r in residues if r.id[0] != " " and not everything.is_in_chain(r)
    ]
    warnings = {}

    def check(gap, residue, atom, other, other_atom):
        if is_too_close(gap, atom, other_atom):
            named = [
                "{name} {number}{insertion_code} (chain {chain}, atom {atom})".format(
                    atom=item.name, **residue_label(owner)
                )
                for owner, item in ((residue, atom), (other, other_atom))
            ]
            warnings[frozenset(named)] = (
                " and ".join(named) + " are " + format(gap, ".2f") + " angstroms apart. "
                "That is closer than expected, so the structure may have an error there."
            )

    report = {
        "name": name,
        "format": "mmcif" if is_cif else "pdb",
        "models": len(models),
        "distance_angstrom": distance,
        "warning_count": 0,
        "warnings": [],
    }
    if chain_a:
        known = sorted({str(r.get_parent().id) for r in residues})
        for chain in (chain_a, chain_b):
            if chain not in known:
                raise ValueError(
                    "there is no chain " + chain + "; the chains are " + ", ".join(known)
                )
        skipped = {id(r) for r in ligands}
        sides = [
            [r for r in residues if r.get_parent().id == chain and id(r) not in skipped]
            for chain in (chain_a, chain_b)
        ]
        finder = AtomFinder(sides[1])
        pairs, touched = [], ({}, {})
        for residue in sides[0]:
            for gap, other, atom, other_atom in finder.near(residue, distance):
                check(gap, residue, atom, other, other_atom)
                touched[0][id(residue)] = touched[1][id(other)] = True
                pairs.append(
                    {
                        "residue_a": residue_label(residue),
                        "residue_b": residue_label(other),
                        "distance_angstrom": round(gap, 2),
                        "atom_a": atom.name,
                        "atom_b": other_atom.name,
                    }
                )
        report.update(
            kind="chains",
            chain_a=chain_a,
            chain_b=chain_b,
            pair_count=len(pairs),
            residues_a=[residue_label(r) for r in sides[0] if id(r) in touched[0]],
            residues_b=[residue_label(r) for r in sides[1] if id(r) in touched[1]],
            pairs=sorted(pairs, key=lambda pair: pair["distance_angstrom"]),
        )
    else:
        found = sorted({r.resname.strip() for r in ligands})
        if ligand_name:
            named = [r for r in residues if r.resname.strip().upper() == ligand_name]
            # A name can also be a normal residue, such as GLU: prefer the ligand.
            ligands = [r for r in named if r.id[0] != " "] or named
        if not ligands:
            raise ValueError(
                ("there is no ligand " + ligand_name if ligand_name else "there are no ligands")
                + (" (found: " + ", ".join(found) + ")" if found else "")
                + "; to compare two chains, set chain_a and chain_b"
            )
        entries = []
        for ligand in ligands:
            nearby = everything.near(ligand, distance)
            for gap, other, atom, other_atom in nearby:
                check(gap, ligand, atom, other, other_atom)
            entries.append(
                {
                    "ligand": residue_label(ligand),
                    "residues": [
                        {
                            **residue_label(other),
                            "is_ligand": other.id[0] != " "
                            and not everything.is_in_chain(other),
                            "distance_angstrom": round(gap, 2),
                            "atom": other_atom.name,
                            "ligand_atom": atom.name,
                        }
                        for gap, other, atom, other_atom in nearby
                    ],
                }
            )
        report.update(kind="ligands", ligand_count=len(entries), ligands=entries)
    messages = list(warnings.values())
    report.update(warning_count=len(messages), warnings=messages[:100])
    # What is printed here goes into the log, and the assistant reads the log.
    for message in messages[:10]:
        print("Warning:", message)
    if len(messages) > 10:
        print("Warning:", len(messages) - 10, "more like these are in the results.")
    write_json(args[5], report)


def op_pdb(args):
    chain_id = args[0]
    residue_a = args[1]
    residue_b = args[2]
    structure_path, output_path = args[3], args[4]
    name, is_cif, models = read_structure(structure_path)
    chains = []
    for chain in models[0].get_chains():
        residues = [r for r in chain.get_residues() if r.id[0] == " "]
        atoms = sum(1 for _ in chain.get_atoms())
        chains.append({"id": chain.id, "residues": len(residues), "atoms": atoms})
    report = {
        "name": name,
        "format": "mmcif" if is_cif else "pdb",
        "models": len(models),
        "chains": chains,
        "residue_count": sum(item["residues"] for item in chains),
        "atom_count": sum(item["atoms"] for item in chains),
        "distance": None,
    }
    if residue_a and residue_b:
        target_chain = None
        if chain_id:
            target_chain = models[0][chain_id]
        else:
            for candidate in models[0].get_chains():
                target_chain = candidate
                break
        if target_chain is None:
            raise ValueError("structure contains no chains")
        def find_residue(number):
            for residue in target_chain.get_residues():
                if residue.id[0] == " " and residue.id[1] == int(number):
                    return residue
            raise ValueError(
                "residue " + str(number) + " not found in chain " + str(target_chain.id)
            )
        res_a = find_residue(residue_a)
        res_b = find_residue(residue_b)
        if "CA" not in res_a or "CA" not in res_b:
            raise ValueError("residue lacks a CA atom")
        report["distance"] = {
            "chain": str(target_chain.id),
            "residue_a": int(residue_a),
            "residue_b": int(residue_b),
            "ca_distance_angstrom": float(res_a["CA"] - res_b["CA"]),
        }
    write_json(output_path, report)


def op_restriction(args):
    enzymes_arg, output_path, input_paths = args[0], args[1], args[2:]
    names = [name.strip() for name in enzymes_arg.split(",") if name.strip()]
    Restriction.RestrictionBatch(names)
    files = []
    for path in input_paths:
        fmt = detect_format(path)
        records = []
        for record in parse_records(path, fmt):
            sites = {}
            for name in names:
                enzyme = getattr(Restriction, name)
                sites[name] = [int(position) for position in enzyme.search(record.seq)]
            records.append(
                {"id": record.id, "length": len(record.seq), "sites": sites}
            )
        files.append(
            {
                "name": os.path.basename(path),
                "format": fmt,
                "records": records,
            }
        )
    write_json(output_path, {"enzymes": names, "files": files})


def op_motifs(args):
    output_path, input_paths = args[0], args[1:]
    files = []
    for path in input_paths:
        sequences = [record.seq for record in parse_records(path)]
        if not sequences:
            raise ValueError("no sequences found in " + os.path.basename(path))
        if len({len(seq) for seq in sequences}) != 1:
            raise ValueError(
                "motif instances in a file must all have the same length: "
                + os.path.basename(path)
            )
        motif = motifs.create(sequences)
        counts = {}
        for letter in sorted(motif.counts.keys()):
            counts[str(letter)] = [float(value) for value in motif.counts[letter]]
        files.append(
            {
                "name": os.path.basename(path),
                "instances": len(sequences),
                "consensus": str(motif.consensus),
                "degenerate_consensus": str(motif.degenerate_consensus),
                "counts": counts,
            }
        )
    write_json(output_path, {"files": files})


def op_entrez_search(args):
    email, database, term, retmax, output_path = args
    Entrez.email = email
    Entrez.tool = "tonina"
    handle = Entrez.esearch(db=database, term=term, retmax=int(retmax))
    try:
        result = Entrez.read(handle)
    finally:
        handle.close()
    ids = [str(item) for item in result.get("IdList", [])]
    write_json(
        output_path,
        {
            "database": database,
            "term": term,
            "count": int(result.get("Count", 0)),
            "retmax": int(retmax),
            "retstart": int(result.get("RetStart", 0)),
            "query_translation": str(result.get("QueryTranslation", "")),
            "ids": ids,
        },
    )


def op_entrez_fetch(args):
    email, database, accession, output_format, output_path = args
    Entrez.email = email
    Entrez.tool = "tonina"
    rettype = "gb" if output_format == "genbank" else "fasta"
    handle = Entrez.efetch(
        db=database, id=accession, rettype=rettype, retmode="text"
    )
    try:
        data = handle.read()
    finally:
        handle.close()
    if isinstance(data, bytes):
        data = data.decode("utf-8", errors="replace")
    if not str(data).strip():
        raise ValueError("Entrez returned an empty record for " + accession)
    write_text(output_path, str(data))


def op_blast(args):
    email = args[0]
    program = args[1]
    database = args[2]
    max_hits = int(args[3])
    fetch_hits = args[4] == "1"
    query_path, output_path = args[5], args[6]
    Entrez.email = email
    Entrez.tool = "tonina"
    NCBIWWW.email = email
    NCBIWWW.tool = "tonina"
    query = first_record(query_path)
    sequence = str(query.seq)
    handle = NCBIWWW.qblast(
        program, database, sequence, hitlist_size=max_hits
    )
    try:
        blast_record = NCBIXML.read(handle)
    finally:
        handle.close()
    if database in {"nt", "nucleotide"}:
        fetch_db = "nucleotide"
    elif database in {"nr", "refseq_protein", "swissprot", "pdb", "protein"}:
        fetch_db = "protein"
    else:
        fetch_db = "nucleotide"
    hits = []
    for alignment in blast_record.alignments[:max_hits]:
        hsp = alignment.hsps[0] if alignment.hsps else None
        hit = {
            "accession": str(alignment.accession or ""),
            "title": str(alignment.title or ""),
            "length": as_int(alignment.length),
            "evalue": as_float(hsp.expect) if hsp is not None else None,
            "bit_score": as_float(hsp.bits) if hsp is not None else None,
            "score": as_float(hsp.score) if hsp is not None else None,
            "identities": as_int(hsp.identities) if hsp is not None else None,
            "align_length": as_int(hsp.align_length) if hsp is not None else None,
        }
        if fetch_hits and alignment.accession:
            try:
                fetch_handle = Entrez.efetch(
                    db=fetch_db,
                    id=alignment.accession,
                    rettype="fasta",
                    retmode="text",
                )
                try:
                    hit["sequence"] = str(fetch_handle.read())
                finally:
                    fetch_handle.close()
            except Exception as exc:
                hit["sequence_error"] = str(exc)[:200]
        hits.append(hit)
    write_json(
        output_path,
        {
            "program": program,
            "database": database,
            "query_id": query.id,
            "query_length": len(sequence),
            "hit_count": len(hits),
            "hits": hits,
        },
    )


OPERATIONS = {
    "convert": op_convert,
    "seq_utils": op_seq_utils,
    "translate": op_translate,
    "align": op_align,
    "tree": op_tree,
    "tree_report": op_tree_report,
    "protein_properties": op_protein_properties,
    "tree_compare": op_tree_compare,
    "consensus_tree": op_consensus_tree,
    "codon_usage": op_codon_usage,
    "contacts": op_contacts,
    "pdb": op_pdb,
    "restriction": op_restriction,
    "motifs": op_motifs,
    "entrez_search": op_entrez_search,
    "entrez_fetch": op_entrez_fetch,
    "blast": op_blast,
}

OPERATIONS[sys.argv[1]](sys.argv[2:])
"""


PROTEIN_FIGURE_SCRIPT = r"""
import sys
from pymol2 import PyMOL

(
    kind,
    input_path,
    output_path,
    style,
    color_by,
    background,
    base_selection,
    width,
    height,
    dpi,
    surface_transparency,
    highlight_selection,
    highlight_color,
    environment_radius,
) = sys.argv[1:]

width = int(width)
height = int(height)
dpi = int(dpi)
surface_transparency = float(surface_transparency)
environment_radius = float(environment_radius)

PALETTE = [
    ("pf_blue", [0.20, 0.47, 0.78]),
    ("pf_orange", [0.90, 0.55, 0.20]),
    ("pf_green", [0.30, 0.65, 0.35]),
    ("pf_rose", [0.75, 0.35, 0.55]),
    ("pf_cyan", [0.35, 0.70, 0.75]),
    ("pf_gold", [0.85, 0.75, 0.30]),
    ("pf_purple", [0.55, 0.40, 0.75]),
    ("pf_brown", [0.60, 0.45, 0.30]),
]
ACCENTS = {
    "red": [0.90, 0.15, 0.15],
    "orange": [0.95, 0.55, 0.10],
    "yellow": [0.95, 0.80, 0.10],
    "green": [0.15, 0.65, 0.25],
    "cyan": [0.10, 0.75, 0.80],
    "blue": [0.15, 0.35, 0.85],
    "magenta": [0.85, 0.15, 0.65],
    "purple": [0.55, 0.25, 0.75],
    "salmon": [0.95, 0.55, 0.50],
    "violet": [0.65, 0.50, 0.90],
}

mol = PyMOL()
mol.start()
cmd = mol.cmd
try:
    cmd.load(input_path, "m", quiet=1)
    if int(cmd.count_atoms("m")) == 0:
        raise SystemExit("structure load produced zero atoms")

    selection = base_selection.strip()
    cmd.select("base", "m" if not selection else f"m and ({selection})")
    if int(cmd.count_atoms("base")) == 0:
        raise SystemExit("selection matched zero atoms")

    cmd.hide("everything", "m")
    for name, rgb in PALETTE:
        cmd.set_color(name, rgb)
    cmd.set_color("pf_gray", [0.65, 0.65, 0.65])
    cmd.set_color("pf_accent", ACCENTS[highlight_color])

    if background == "white":
        cmd.bg_color("white")
        cmd.set("ray_opaque_background", 1)
    elif background == "black":
        cmd.bg_color("black")
        cmd.set("ray_opaque_background", 1)
    else:
        cmd.bg_color("white")
        cmd.set("ray_opaque_background", 0)

    if color_by == "chain":
        chains = [str(chain) for chain in cmd.get_chains("base") if str(chain).strip()]
        if not chains:
            cmd.color(PALETTE[0][0], "base")
        else:
            for index, chain in enumerate(chains):
                name = PALETTE[index % len(PALETTE)][0]
                cmd.select("pf_chain", f"base and chain {chain}")
                if int(cmd.count_atoms("pf_chain")) > 0:
                    cmd.color(name, "pf_chain")
                cmd.delete("pf_chain")
    elif color_by == "secondary_structure":
        cmd.color("pf_green", "base")
        cmd.select("pf_ss_h", "base and ss H")
        cmd.color("pf_rose", "pf_ss_h")
        cmd.select("pf_ss_s", "base and ss S")
        cmd.color("pf_gold", "pf_ss_s")
        cmd.delete("pf_ss_h")
        cmd.delete("pf_ss_s")
    elif color_by == "spectrum":
        cmd.spectrum("resi", "rainbow", "base")
    elif color_by == "b_factor":
        cmd.spectrum("b", "rainbow", "base")
    else:
        cmd.color("pf_gray", "base")

    if style == "cartoon":
        cmd.show("cartoon", "base")
    elif style == "surface":
        cmd.show("surface", "base")
        cmd.set("transparency", surface_transparency)
    elif style == "cartoon_surface":
        cmd.show("cartoon", "base")
        cmd.show("surface", "base")
        cmd.set("transparency", surface_transparency)
    elif style == "sticks":
        cmd.show("sticks", "base")
    elif style == "spheres":
        cmd.show("spheres", "base")
        cmd.set("sphere_scale", 0.25)

    if kind == "highlight":
        cmd.select("highlight", f"m and ({highlight_selection.strip()})")
        if int(cmd.count_atoms("highlight")) == 0:
            raise SystemExit("highlight selection matched zero atoms")
        cmd.show("sticks", "highlight")
        cmd.color("pf_gray", "highlight")
        cmd.color("pf_accent", "highlight and elem C")
        cmd.color("blue", "highlight and elem N")
        cmd.color("red", "highlight and elem O")
        cmd.color("yellow", "highlight and elem S")
        if environment_radius > 0:
            cmd.select(
                "env",
                f"byres (highlight around {environment_radius}) and not highlight",
            )
            if int(cmd.count_atoms("env")) > 0:
                cmd.show("sticks", "env")
                cmd.color("pf_gray", "env")
        cmd.orient("m")
    else:
        cmd.orient("base")

    cmd.png(output_path, width=width, height=height, dpi=dpi, quiet=1)
finally:
    mol.stop()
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


def _png_dimensions(path: Path) -> tuple[int, int]:
    with path.open("rb") as handle:
        header = handle.read(24)
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a PNG file.")
    if header[12:16] != b"IHDR":
        raise ValueError("PNG is missing an IHDR chunk.")
    width = int.from_bytes(header[16:20], "big")
    height = int.from_bytes(header[20:24], "big")
    if width <= 0 or height <= 0:
        raise ValueError("PNG has invalid dimensions.")
    return width, height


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
            elif adapter == "biopython_seq_utils" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    ok = (
                        isinstance(report.get("files"), list)
                        and report.get("files")
                        and isinstance(report.get("record_count"), int)
                        and report["record_count"] > 0
                    )
                    add(
                        f"{group}:{rel}:metrics",
                        bool(ok),
                        "Sequence metrics present."
                        if ok
                        else "Missing files/record_count or no sequences parsed.",
                    )
            elif adapter == "biopython_convert":
                ext = Path(rel).suffix.lower()
                try:
                    with host.open("r", encoding="utf-8", errors="replace") as handle:
                        head = [handle.readline() for _ in range(4)]
                    text = "".join(head)
                    first = next((line.strip() for line in head if line.strip()), "")
                    if ext in {".fasta", ".fa", ".fna", ".faa", ".fas", ".ffn", ".frn"}:
                        ok, message = first.startswith(">"), "FASTA header present."
                    elif ext in {".fastq", ".fq"}:
                        ok = (
                            bool(head)
                            and head[0].startswith("@")
                            and len(head) > 2
                            and head[2].startswith("+")
                        )
                        message = "FASTQ record present."
                    elif ext == ".gb":
                        ok, message = first.startswith("LOCUS"), "GenBank LOCUS header present."
                    elif ext == ".embl":
                        ok, message = first.startswith("ID "), "EMBL ID header present."
                    elif ext == ".aln":
                        ok, message = first.upper().startswith("CLUSTAL"), "Clustal header present."
                    elif ext == ".phy":
                        ok = bool(re.match(r"^\s*\d+\s+\d+", head[0] if head else ""))
                        message = "PHYLIP header present."
                    elif ext == ".nex":
                        ok, message = "#NEXUS" in text.upper(), "NEXUS header present."
                    else:
                        ok, message = bool(first), "Converted file has content."
                    add(
                        f"{group}:{rel}:format",
                        bool(ok),
                        message if ok else "Missing " + message.lower().rstrip(".") + ".",
                    )
                except OSError as exc:
                    add(f"{group}:{rel}:format", False, str(exc))
            elif adapter == "biopython_translate" and rel.endswith(".fasta"):
                with open(host, "r", encoding="utf-8", errors="replace") as handle:
                    first = handle.readline().strip()
                add(
                    f"{group}:{rel}:fasta",
                    first.startswith(">"),
                    "Translated FASTA header present."
                    if first.startswith(">")
                    else "No FASTA header.",
                )
            elif adapter == "biopython_align" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    ok = (
                        isinstance(report.get("alignment"), str)
                        and bool(report["alignment"])
                        and isinstance(report.get("score"), (int, float))
                        and isinstance(report.get("query_id"), str)
                        and isinstance(report.get("target_id"), str)
                    )
                    add(
                        f"{group}:{rel}:alignment",
                        bool(ok),
                        "Alignment result present."
                        if ok
                        else "Missing alignment/score/query_id/target_id.",
                    )
            elif adapter in _BIO_TREE_BUILDERS and rel.endswith(".nwk"):
                try:
                    text = host.read_text(encoding="utf-8", errors="replace").strip()
                except OSError as exc:
                    add(f"{group}:{rel}:newick", False, str(exc))
                else:
                    ok = text.endswith(";") and "(" in text
                    add(
                        f"{group}:{rel}:newick",
                        ok,
                        "Newick tree present." if ok else "Not a Newick tree.",
                    )
            elif adapter in _BIO_TREE_BUILDERS and rel.endswith(".txt"):
                try:
                    text = host.read_text(encoding="utf-8", errors="replace")
                except OSError as exc:
                    add(f"{group}:{rel}:ascii", False, str(exc))
                else:
                    ok = bool(text.strip())
                    add(
                        f"{group}:{rel}:ascii",
                        ok,
                        "ASCII tree present." if ok else "ASCII tree is empty.",
                    )
            elif adapter == "biopython_tree_report" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    ok = isinstance(report.get("format"), str) and isinstance(
                        report.get("terminal_taxa"), list
                    )
                    add(
                        f"{group}:{rel}:tree_report",
                        ok,
                        "Tree report present."
                        if ok
                        else "Missing format/terminal_taxa.",
                    )
            elif adapter == "biopython_protein_properties" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    calculated = report.get("calculated_count")
                    ok = (
                        isinstance(report.get("files"), list)
                        and isinstance(calculated, int)
                        and calculated > 0
                    )
                    add(
                        f"{group}:{rel}:protein_properties",
                        ok,
                        f"Properties of {calculated} of {report.get('record_count')} "
                        "proteins present."
                        if ok
                        else "Missing files, or no protein was calculated.",
                    )
            elif adapter == "biopython_tree_compare" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    ok = isinstance(report.get("robinson_foulds"), int) and bool(
                        report.get("shared_taxa")
                    )
                    add(
                        f"{group}:{rel}:tree_comparison",
                        ok,
                        "Tree comparison present."
                        if ok
                        else "Missing robinson_foulds/shared_taxa.",
                    )
            elif adapter in _BIO_REPORT_CHECKS and rel.endswith(".json"):
                is_complete, label = _BIO_REPORT_CHECKS[adapter]
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    ok = bool(is_complete(report))
                    add(
                        f"{group}:{rel}:{adapter.removeprefix('biopython_')}",
                        ok,
                        f"{label} present." if ok else f"{label} missing or incomplete.",
                    )
            elif adapter == "biopython_pdb" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    ok = (
                        isinstance(report.get("models"), int)
                        and report["models"] >= 1
                        and isinstance(report.get("chains"), list)
                        and bool(report["chains"])
                    )
                    add(
                        f"{group}:{rel}:structure",
                        bool(ok),
                        "Structure report present."
                        if ok
                        else "Missing models/chains in structure report.",
                    )
            elif adapter == "biopython_restriction" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    ok = (
                        isinstance(report.get("enzymes"), list)
                        and bool(report["enzymes"])
                        and isinstance(report.get("files"), list)
                    )
                    add(
                        f"{group}:{rel}:restriction",
                        bool(ok),
                        "Restriction report present."
                        if ok
                        else "Missing enzymes/files in restriction report.",
                    )
            elif adapter == "biopython_motifs" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    files = report.get("files")
                    ok = (
                        isinstance(files, list)
                        and bool(files)
                        and all(
                            isinstance(item, dict)
                            and isinstance(item.get("consensus"), str)
                            and bool(item["consensus"])
                            for item in files
                        )
                    )
                    add(
                        f"{group}:{rel}:motifs",
                        bool(ok),
                        "Motif report present."
                        if ok
                        else "Missing consensus in motif report.",
                    )
            elif adapter == "biopython_entrez_search" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    ok = isinstance(report.get("count"), int) and isinstance(
                        report.get("ids"), list
                    )
                    add(
                        f"{group}:{rel}:entrez_search",
                        ok,
                        "Entrez search report present."
                        if ok
                        else "Missing count/ids in Entrez search report.",
                    )
            elif adapter == "biopython_entrez_fetch":
                try:
                    with host.open("r", encoding="utf-8", errors="replace") as handle:
                        first = next(
                            (
                                line.strip()
                                for line in (handle.readline() for _ in range(5))
                                if line.strip()
                            ),
                            "",
                        )
                except OSError as exc:
                    add(f"{group}:{rel}:record", False, str(exc))
                else:
                    if rel.endswith(".gb"):
                        ok = first.startswith("LOCUS")
                        message = "GenBank LOCUS header present."
                    elif rel.endswith(".fasta"):
                        ok = first.startswith(">")
                        message = "FASTA header present."
                    else:
                        ok, message = bool(first), "Fetched record has content."
                    add(
                        f"{group}:{rel}:record",
                        bool(ok),
                        message if ok else "Missing record header.",
                    )
            elif adapter == "biopython_blast" and rel.endswith(".json"):
                try:
                    report = json.loads(host.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    add(f"{group}:{rel}:json", False, str(exc))
                else:
                    ok = (
                        isinstance(report.get("program"), str)
                        and isinstance(report.get("hits"), list)
                        and isinstance(report.get("hit_count"), int)
                        and report["hit_count"] == len(report["hits"])
                    )
                    add(
                        f"{group}:{rel}:blast",
                        ok,
                        "BLAST hits report present."
                        if ok
                        else "Missing program/hits in BLAST report.",
                    )
            elif adapter == "pydock_blastermaster" and rel.endswith("settings.yaml"):
                try:
                    first = host.read_text(encoding="utf-8", errors="replace").splitlines()[0]
                except (OSError, IndexError) as exc:
                    add(f"{group}:{rel}:settings", False, str(exc))
                else:
                    ok = "by blastermaster" in first
                    add(
                        f"{group}:{rel}:settings",
                        ok,
                        "Blastermaster settings header present."
                        if ok
                        else "Missing blastermaster settings header.",
                    )
            elif adapter == "pydock_blastermaster" and rel.endswith("blastermaster_config.yaml"):
                try:
                    text = host.read_text(encoding="utf-8", errors="replace")
                except OSError as exc:
                    add(f"{group}:{rel}:config", False, str(exc))
                else:
                    ok = "dock_files_generation" in text
                    add(
                        f"{group}:{rel}:config",
                        ok,
                        "Blastermaster config present."
                        if ok
                        else "Missing dock_files_generation section.",
                    )
            elif adapter == "pydock_ligand_build" and rel.endswith(".db2.gz"):
                try:
                    with gzip.open(host, "rt", encoding="utf-8", errors="replace") as handle:
                        head = handle.read(1024)
                except (OSError, EOFError) as exc:
                    add(f"{group}:{rel}:db2_gzip", False, str(exc))
                else:
                    ok = bool(head.strip())
                    add(
                        f"{group}:{rel}:db2_gzip",
                        ok,
                        "Compressed DB2 ligand library present."
                        if ok
                        else "DB2 gzip contains no data.",
                    )
            elif adapter == "pydock_dock" and rel.endswith("scores.csv.gz"):
                try:
                    with gzip.open(host, "rt", encoding="utf-8", errors="replace", newline="") as handle:
                        reader = csv.reader(handle)
                        header = next(reader, [])
                        rows = [row for _, row in zip(range(2), reader)]
                except (OSError, EOFError, csv.Error) as exc:
                    add(f"{group}:{rel}:scores", False, str(exc))
                else:
                    expected = {"name", "source", "status", "rank", "total"}
                    ok = expected <= set(header) and bool(rows)
                    add(
                        f"{group}:{rel}:scores",
                        ok,
                        "Docking scores table present."
                        if ok
                        else "Missing expected score columns or rows.",
                    )
            elif adapter == "pydock_dock" and rel.endswith("poses.mol2.gz"):
                try:
                    with gzip.open(host, "rt", encoding="utf-8", errors="replace") as handle:
                        head = handle.read(4096)
                except (OSError, EOFError) as exc:
                    add(f"{group}:{rel}:poses", False, str(exc))
                else:
                    ok = "@<TRIPOS>MOLECULE" in head
                    add(
                        f"{group}:{rel}:poses",
                        ok,
                        "Docked mol2 poses present."
                        if ok
                        else "No TRIPOS molecule record found.",
                    )
            elif adapter == "pydock_dock" and rel.endswith("progress.tsv"):
                try:
                    first = host.read_text(encoding="utf-8", errors="replace").splitlines()[0]
                except (OSError, IndexError) as exc:
                    add(f"{group}:{rel}:progress", False, str(exc))
                else:
                    ok = first.startswith("#")
                    add(
                        f"{group}:{rel}:progress",
                        ok,
                        "Docking progress manifest present."
                        if ok
                        else "Missing progress header.",
                    )
            elif adapter == "pydock_score" and rel.endswith(".csv"):
                try:
                    with host.open("r", encoding="utf-8", errors="replace", newline="") as handle:
                        reader = csv.reader(handle)
                        header = next(reader, [])
                        rows = [row for _, row in zip(range(2), reader)]
                except (OSError, csv.Error) as exc:
                    add(f"{group}:{rel}:scores", False, str(exc))
                else:
                    expected = {
                        "name",
                        "entry",
                        "status",
                        "electrostatic",
                        "van_der_waals",
                        "polar_desolv",
                        "apolar_desolv",
                        "total",
                    }
                    ok = expected <= set(header) and bool(rows)
                    add(
                        f"{group}:{rel}:scores",
                        ok,
                        "Pose scores table present."
                        if ok
                        else "Missing expected score columns or rows.",
                    )
            elif adapter == "pydock_zinc_query" and rel.endswith(".txt"):
                try:
                    lines = [
                        line.strip()
                        for line in host.read_text(encoding="utf-8", errors="replace").splitlines()
                        if line.strip()
                    ]
                except OSError as exc:
                    add(f"{group}:{rel}:bundles", False, str(exc))
                else:
                    ok = bool(lines) and "://" in lines[0]
                    add(
                        f"{group}:{rel}:bundles",
                        ok,
                        "ZINC22 bundle URL list present."
                        if ok
                        else "Bundle list is empty or not URLs.",
                    )
            elif adapter in _PROTEIN_FIGURE_ADAPTERS and rel.endswith(".png"):
                try:
                    width, height = _png_dimensions(host)
                except (OSError, ValueError) as exc:
                    add(f"{group}:{rel}:png", False, str(exc))
                else:
                    add(
                        f"{group}:{rel}:png",
                        True,
                        f"PNG image {width}x{height}.",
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
            elif adapter in _SCRNA_QC_ADAPTERS and rel.endswith(".h5ad"):
                with open(host, "rb") as handle:
                    is_hdf5 = handle.read(8) == b"\x89HDF\r\n\x1a\n"
                add(
                    f"{group}:{rel}:hdf5",
                    is_hdf5,
                    "HDF5 signature present." if is_hdf5 else "Not an HDF5 file.",
                )
            elif adapter in _SCRNA_QC_ADAPTERS and rel.endswith(".png"):
                try:
                    width, height = _png_dimensions(host)
                    add(f"{group}:{rel}:png", True, f"{width}x{height} PNG.")
                except ValueError as exc:
                    add(f"{group}:{rel}:png", False, str(exc))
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
