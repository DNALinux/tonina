"""Reference citations shown for runs: Tonina, the used skills, OmicsContainers."""
from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings

# Keep in step with CITATION.cff when a new version is released.
TONINA_CITATION = (
    "Bassi, S., Sutan, J., & González, V. (2026). "
    "Tonina: The DNALinux AI Workspace for Bioinformatics (Version v0.9.1) "
    "[Computer software]. https://doi.org/10.5281/zenodo.25733735"
)

OMICSCONTAINERS_CITATION = (
    "Bassi, S., González, V., Rozenberg, G. Y., Nair, D. S., Yang, T., "
    "& Mercado, F. (2026). OmicsContainers [Computer software]. Zenodo. "
    "https://doi.org/10.5281/zenodo.25403044"
)

_ADAPTER_SKILLS = {
    "fastqc": "fastqc",
    "fastp": "fastp",
    "bwa_index": "bwamem",
    "bwa_mem": "bwamem",
    "samtools_sort": "samtools",
    "samtools_index": "samtools",
    "spades": "spades",
    "biopython_stats": "biopython",
    "biopython_convert": "biopython",
    "biopython_seq_utils": "biopython",
    "biopython_translate": "biopython",
    "biopython_align": "biopython",
    "biopython_tree": "biopython",
    "biopython_tree_report": "biopython",
    "biopython_protein_properties": "biopython",
    "biopython_tree_compare": "biopython",
    "biopython_consensus_tree": "biopython",
    "biopython_codon_usage": "biopython",
    "biopython_contacts": "biopython",
    "biopython_pdb": "biopython",
    "biopython_restriction": "biopython",
    "biopython_motifs": "biopython",
    "biopython_entrez_search": "biopython",
    "biopython_entrez_fetch": "biopython",
    "biopython_blast": "biopython",
    "seurat_load_qc": "seurat_load_qc",
    "seurat_normalize_hvg": "seurat_normalize_hvg",
    "seurat_hvg_report": "seurat_hvg_report",
    "seurat_integrate_rpca": "seurat_integrate_rpca",
    "seurat_cluster": "seurat_cluster",
    "seurat_annotate": "seurat_annotate",
    "scrna_qc_h5": "single_cell_rna_qc",
    "scrna_qc_mtx": "single_cell_rna_qc",
    "sra_prefetch": "sra-toolkit",
    "sra_fasterq_paired": "sra-toolkit",
    "sra_fasterq_single": "sra-toolkit",
    "geo_download": "geo_download",
    "via_align": "via-align",
    "via_align_superpose": "via-align",
    "via_align_search": "via-align",
    "via_align_all_vs_all": "via-align",
    "pydock_blastermaster": "pydock",
    "pydock_ligand_build": "pydock",
    "pydock_dock": "pydock",
    "pydock_score": "pydock",
    "pydock_zinc_query": "pydock",
    "protein_figure_render": "protein_figure",
    "protein_figure_highlight": "protein_figure",
}

_SKILL_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_CITATION_HEADING_RE = re.compile(
    r"^##\s+(?:citation|how to cite)\s*$", re.IGNORECASE | re.MULTILINE
)
_NEXT_HEADING_RE = re.compile(r"^##\s+", re.MULTILINE)


def _skill_root() -> Path:
    return Path(settings.DNALINUX_SKILLS_DIR)


def _skill_exists(name: str) -> bool:
    if not name or not _SKILL_NAME_RE.fullmatch(name) or name in {".", ".."}:
        return False
    return (_skill_root() / name / "SKILL.md").is_file()


def skill_for_step(step) -> str | None:
    tool_version = step.tool_version
    adapter = getattr(tool_version, "adapter", "") or ""
    mapped = _ADAPTER_SKILLS.get(adapter)
    if mapped and _skill_exists(mapped):
        return mapped
    slug = getattr(getattr(tool_version, "tool", None), "slug", "") or ""
    candidates = [
        adapter,
        adapter.replace("_", "-"),
        slug,
        slug.replace("-", "_"),
        slug.replace("_", "-"),
    ]
    for candidate in candidates:
        if _skill_exists(candidate):
            return candidate
    return None


def _plain_citation(text: str) -> str:
    lines: list[str] = []
    for raw in text.strip().splitlines():
        line = raw.strip()
        if not line:
            lines.append("")
            continue
        line = re.sub(r"^[-*]\s+", "• ", line)
        line = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r"\1 (\2)", line)
        line = line.replace("**", "").replace("`", "")
        line = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", line)
        lines.append(line)
    return "\n".join(lines).strip()


def citation_blocks_for_skill(skill_name: str) -> list[str]:
    if not _skill_exists(skill_name):
        return []
    try:
        text = (_skill_root() / skill_name / "SKILL.md").read_text(
            encoding="utf-8", errors="replace"
        )
    except OSError:
        return []
    heading = _CITATION_HEADING_RE.search(text)
    if heading is None:
        return []
    section = text[heading.end() :]
    next_heading = _NEXT_HEADING_RE.search(section)
    if next_heading is not None:
        section = section[: next_heading.start()]
    blocks: list[str] = []
    for raw in re.split(r"\n\s*\n", section):
        cleaned = _plain_citation(raw)
        if cleaned:
            blocks.append(cleaned)
    return blocks


def references_for_steps(steps) -> list[dict]:
    references: list[dict] = [
        {"name": "DNALinux Tonina", "citation": TONINA_CITATION}
    ]
    seen_skills: set[str] = set()
    seen_blocks: set[str] = set()
    used_skill = False
    ordered = sorted(steps, key=lambda step: (step.index, str(step.id)))
    for step in ordered:
        skill = skill_for_step(step)
        if not skill:
            continue
        used_skill = True
        if skill in seen_skills:
            continue
        seen_skills.add(skill)
        fresh_blocks = [
            block
            for block in citation_blocks_for_skill(skill)
            if block not in seen_blocks
        ]
        if not fresh_blocks:
            continue
        seen_blocks.update(fresh_blocks)
        references.append(
            {"name": skill, "citation": "\n\n".join(fresh_blocks)}
        )
    if used_skill:
        references.append(
            {"name": "OmicsContainers", "citation": OMICSCONTAINERS_CITATION}
        )
    return references
