"""Shared discovery helpers for the pinned Tonina skill tree."""
from __future__ import annotations

import re
from pathlib import Path

import yaml
from django.conf import settings


def skill_catalog() -> list[dict]:
    """Read the skill index (frontmatter metadata only) from disk."""
    catalog: list[dict] = []
    root = Path(settings.DNALINUX_SKILLS_DIR)
    for path in sorted(root.glob("*/SKILL.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        match = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
        if not match:
            continue
        try:
            header = yaml.safe_load(match.group(1))
        except yaml.YAMLError:
            continue
        if not isinstance(header, dict) or not header.get("name"):
            continue
        hermes = (header.get("metadata") or {}).get("hermes") or {}
        catalog.append(
            {
                "name": str(header["name"]),
                "description": str(header.get("description") or ""),
                "category": str(hermes.get("category") or ""),
                "tags": [str(tag) for tag in hermes.get("tags") or []],
                "path": path,
            }
        )
    return catalog


def enabled_skill_catalog(allowed=None) -> list[dict]:
    """Skills this server enables, limited to a user's catalogs when given.

    ``allowed`` is an ``apps.catalogs.services.Allowed``.
    """
    enabled = list(settings.DNALINUX_ENABLED_SKILLS)
    all_enabled = not enabled or "*" in enabled
    return [
        item
        for item in skill_catalog()
        if (all_enabled or item["name"] in enabled)
        and (allowed is None or allowed.skill(item["name"]))
    ]


def skill_index_prompt(allowed=None) -> str:
    """Compact always-on skill index for the chat system prompt."""
    skills = enabled_skill_catalog(allowed)
    if not skills:
        return ""
    lines = [
        "## Available Tonina skills",
        "Before answering any data, download, analysis, or workflow request, scan "
        "the skills listed below. If a skill matches or is even partially relevant, "
        "you MUST load it before acting and follow its instructions, adapted to the "
        "tools available in Tonina (see any `In Tonina` section in the skill). "
        "Skills are NOT tools and `tool_search` does not index skills. To load a "
        "skill, call `mcp__dnalinux__get_skill` via `tool_call` with "
        '{"name": "<exact skill name from the list>"}; if its schema is not loaded '
        'yet, call `tool_describe` with names ["mcp__dnalinux__get_skill"] first. '
        "Never wait for the user to mention or name a skill, and never claim a "
        "listed skill is unavailable without trying `get_skill`. If the user asks "
        "which skills exist or how many there are, call `list_skills` for the "
        "authoritative count.",
        "",
    ]
    for item in skills:
        description = " ".join(str(item.get("description") or "").split())
        if len(description) > 400:
            description = description[:397].rstrip() + "..."
        suffix = f": {description}" if description else ""
        lines.append(f"- {item['name']}{suffix}")
    return "\n".join(lines)


_STOPWORDS = {
    "and", "are", "but", "can", "create", "for", "from", "get", "has",
    "have", "into", "make", "new", "not", "now", "object", "objects",
    "please", "run", "that", "the", "this", "use", "using", "with",
    "you", "your",
}
_ACCESSION_RE = re.compile(
    r"\b(GSM|GSE|SRR|ERR|DRR|PRJNA|SAMN|SRX|SRP)\d+\b", re.I
)


def _score_skills(query: str) -> list[tuple[int, dict]]:
    """Score every enabled skill against a user request, best first."""
    text = str(query or "").strip().lower()
    if not text:
        return []
    tokens = {
        token
        for token in re.findall(r"[a-z0-9]+", text)
        if len(token) >= 3 and token not in _STOPWORDS
    }
    accessions = [match.group(1).lower() for match in _ACCESSION_RE.finditer(text)]
    scored: list[tuple[int, dict]] = []
    for item in enabled_skill_catalog():
        name_hay = str(item.get("name") or "").lower()
        tag_hay = " ".join(str(tag) for tag in (item.get("tags") or [])).lower()
        desc_hay = str(item.get("description") or "").lower()
        haystack = " ".join([name_hay, tag_hay, desc_hay])
        score = 0
        for token in tokens:
            if token in name_hay:
                score += 3
            elif token in tag_hay:
                score += 2
            elif token in desc_hay:
                score += 1
            elif len(token) >= 5 and any(
                token[:5] in field for field in (name_hay, tag_hay, desc_hay)
            ):
                score += 1
        for prefix in accessions:
            if prefix in name_hay:
                score += 5
            elif prefix in haystack:
                score += 4
        scored.append((score, item))
    scored.sort(key=lambda row: (-row[0], str(row[1].get("name") or "")))
    return scored


def match_skills(
    query: str, *, limit: int = 1, min_score: int = 2, allowed=None
) -> list[dict]:
    """Return enabled skills whose metadata matches a user request."""
    matches = [
        item
        for score, item in _score_skills(query)
        if score >= min_score and (allowed is None or allowed.skill(item["name"]))
    ]
    return matches[: max(1, limit)]


def better_match_that_is_off(query: str, allowed, *, min_score: int = 3) -> str | None:
    """Name the skill that fits a request better than any skill that is on."""
    scored = _score_skills(query)
    best_on = max((s for s, item in scored if allowed.skill(item["name"])), default=0)
    for score, item in scored:
        if not allowed.skill(item["name"]) and score >= max(min_score, best_on + 1):
            return item["name"]
    return None


def auto_loaded_skill_prompt(query: str, allowed=None) -> str:
    """Include the matching skill's full instructions directly in the prompt.

    This avoids relying on the model to call get_skill through Hermes' deferred
    tool bridge before following a skill (e.g. GEO/GSM downloads, Seurat load).
    """
    return _skills_section(
        match_skills(query, allowed=allowed),
        "## Auto-loaded Tonina skill guidance",
        "The user request matched the skill(s) below. Follow the In Tonina "
        "instructions in each skill directly using the available DNALinux MCP "
        "tools; do not fetch reCAPTCHA-protected web pages or ask the user for "
        "links the skill already defines.",
    )


def run_skill_prompt(directory: str | None, allowed=None) -> str:
    """Include the skill of a tool that ran, to explain its results."""
    items = [
        item
        for item in enabled_skill_catalog(allowed)
        if Path(item["path"]).parent.name == directory
    ]
    return _skills_section(
        items,
        "## Skill of the tool that ran",
        "Use it to explain what the result files are for and which step comes "
        "next. It describes the tool in general, not this run.",
    )


def _skills_section(items: list[dict], title: str, intro: str) -> str:
    sections = [title, intro]
    for item in items:
        try:
            content = Path(item["path"]).read_text(encoding="utf-8")
        except OSError:
            continue
        sections.append(f"### Skill: {item['name']}\n\n{content[:16000]}")
    return "\n\n".join(sections) if len(sections) > 2 else ""
