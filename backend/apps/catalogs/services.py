"""Which skills and tools each user sees.

A catalog is a named list of skill names and tool slugs. Users turn on any
number of starter catalogs (tool-catalog/catalogs.yaml) and catalogs of their
own; the core catalog is always on. Users who never chose have the default one.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml
from django.conf import settings
from django.db import transaction

from apps.agent.skills import enabled_skill_catalog
from apps.runs.references import skill_for_step
from apps.tool_catalog.models import ToolDefinition
from apps.tool_catalog.services import current_versions

from .models import Catalog, CatalogSelection

EXPORT_FORMAT = "tonina-catalog"
EXPORT_VERSION = 1

# Saved in place of catalog keys when a user chooses Everything.
_EVERYTHING = ["*"]


class CatalogError(Exception):
    pass


@dataclass(frozen=True)
class CatalogInfo:
    """A starter catalog or a user's own, in one shape."""

    key: str
    name: str
    description: str
    skills: tuple[str, ...]
    tools: tuple[str, ...]
    builtin: bool


@dataclass(frozen=True)
class Allowed:
    """The skills and tools a user can use. ``None`` means no restriction."""

    skills: frozenset[str] | None = None
    tools: frozenset[str] | None = None

    def skill(self, name: str) -> bool:
        return self.skills is None or name in self.skills

    def tool(self, slug: str) -> bool:
        return self.tools is None or slug in self.tools


def _info(key: str, data: dict) -> CatalogInfo:
    return CatalogInfo(
        key=key,
        name=data["name"],
        description=data.get("description", ""),
        skills=tuple(data.get("skills") or ()),
        tools=tuple(data.get("tools") or ()),
        builtin=True,
    )


@lru_cache(maxsize=4)
def _load(path: str, _mtime: int) -> tuple[CatalogInfo, tuple[CatalogInfo, ...], str]:
    with open(path, encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)
    return (
        _info("core", payload["core"]),
        tuple(_info(item["slug"], item) for item in payload["catalogs"]),
        payload["default"],
    )


def _definitions() -> tuple[CatalogInfo, tuple[CatalogInfo, ...], str]:
    path = Path(settings.DNALINUX_STARTER_CATALOGS_PATH)
    return _load(str(path), path.stat().st_mtime_ns)


def core_catalog() -> CatalogInfo:
    return _definitions()[0]


def catalogs_for(user) -> list[CatalogInfo]:
    """Starter catalogs, then the user's own."""
    return [
        *_definitions()[1],
        *(
            CatalogInfo(
                key=str(item.pk),
                name=item.name,
                description=item.description,
                skills=tuple(item.skills),
                tools=tuple(item.tools),
                builtin=False,
            )
            for item in Catalog.objects.filter(owner=user)
        ),
    ]


def selected_keys(user) -> list[str] | None:
    """Keys of the catalogs that are on, or None when everything is."""
    selection = CatalogSelection.objects.filter(user=user).first()
    if selection is None:
        return [_definitions()[2]]
    return None if selection.keys == _EVERYTHING else list(selection.keys)


def allowed_for(user) -> Allowed:
    keys = selected_keys(user)
    if keys is None:
        return Allowed()
    active = [core_catalog(), *(c for c in catalogs_for(user) if c.key in keys)]
    return Allowed(
        skills=frozenset(name for catalog in active for name in catalog.skills),
        tools=frozenset(slug for catalog in active for slug in catalog.tools),
    )


def select(user, keys: list[str] | None) -> None:
    """Turn on exactly these catalogs; None turns everything on."""
    if keys is None:
        CatalogSelection.objects.update_or_create(
            user=user, defaults={"keys": _EVERYTHING}
        )
        return
    known = {catalog.key for catalog in catalogs_for(user)}
    unknown = [key for key in keys if key not in known]
    if unknown:
        raise CatalogError(f"Unknown catalog: {', '.join(unknown)}.")
    if not keys:
        raise CatalogError("Select at least one catalog, or choose Everything.")
    CatalogSelection.objects.update_or_create(
        user=user, defaults={"keys": list(dict.fromkeys(keys))}
    )


def delete_catalog(catalog: Catalog) -> None:
    with transaction.atomic():
        keys = selected_keys(catalog.owner)
        key = str(catalog.pk)
        if keys and key in keys:
            keys.remove(key)
            if not keys:
                raise CatalogError(
                    "This is the only catalog you have on. Turn on another one, "
                    "or Everything, before deleting it."
                )
            select(catalog.owner, keys)
        catalog.delete()


# --- what can go in a catalog ----------------------------------------------


def _tools_by_skill() -> dict[str, list[str]]:
    """Map each skill to the tools that run it, so they can be picked together."""
    names = {Path(item["path"]).parent.name: item["name"] for item in enabled_skill_catalog()}
    related: dict[str, set[str]] = {}

    class Step:  # skill_for_step only reads tool_version
        def __init__(self, tool_version):
            self.tool_version = tool_version

    for version in current_versions():
        name = names.get(skill_for_step(Step(version)) or "")
        if name:
            related.setdefault(name, set()).add(version.tool.slug)
    return {name: sorted(slugs) for name, slugs in related.items()}


def available_items() -> dict:
    related = _tools_by_skill()
    slugs = {version.tool.slug for version in current_versions()}
    return {
        "skills": [
            {
                "name": item["name"],
                "description": item["description"],
                "tools": related.get(item["name"], []),
            }
            for item in enabled_skill_catalog()
        ],
        "tools": [
            {"slug": tool.slug, "name": tool.name, "description": tool.description}
            for tool in ToolDefinition.objects.filter(slug__in=slugs)
        ],
    }


def split_known(skills: list[str], tools: list[str]) -> tuple[list, list, dict]:
    """Keep the names this server has; report the rest."""
    have_skills = {item["name"] for item in enabled_skill_catalog()}
    have_tools = {version.tool.slug for version in current_versions()}
    skills, tools = list(dict.fromkeys(skills)), list(dict.fromkeys(tools))
    missing = {
        "skills": [name for name in skills if name not in have_skills],
        "tools": [slug for slug in tools if slug not in have_tools],
    }
    return (
        [name for name in skills if name in have_skills],
        [slug for slug in tools if slug in have_tools],
        missing,
    )


# --- sharing ----------------------------------------------------------------


def export_catalog(catalog: CatalogInfo) -> dict:
    return {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "name": catalog.name,
        "description": catalog.description,
        "skills": list(catalog.skills),
        "tools": list(catalog.tools),
    }


def free_name(user, name: str) -> str:
    """Return name, or "name (2)" and so on when the user already has it."""
    taken = {catalog.name.lower() for catalog in catalogs_for(user)}
    candidate, number = name, 2
    while candidate.lower() in taken:
        suffix = f" ({number})"
        candidate = name[: 80 - len(suffix)] + suffix
        number += 1
    return candidate


# --- requests outside the selection ------------------------------------------


def _off_catalogs(user, field: str, value: str) -> list[str]:
    keys = selected_keys(user) or []
    return [
        catalog.name
        for catalog in catalogs_for(user)
        if catalog.key not in keys and value in getattr(catalog, field)
    ]


def turn_on_hint(user, *, skill: str = "", tool: str = "") -> str:
    """Say which catalog to turn on to get a skill or tool that is off."""
    names = _off_catalogs(user, *(("skills", skill) if skill else ("tools", tool)))
    if names:
        listed = " or ".join(f'"{name}"' for name in names)
        return (
            f"It is in the {listed} catalog, which is off. Tell the user they can "
            "turn it on in Settings → Catalogs."
        )
    return (
        "It is in none of the user's catalogs. Tell the user they can choose "
        "Everything, or add it to a catalog, in Settings → Catalogs."
    )


def off_catalogs_prompt(user) -> str:
    """Short system prompt note on what the catalogs that are off would add.

    Catalogs overlap, and a copy has its original's description, so list only
    the items that are missing. Otherwise the model takes the shared ones for off.
    """
    allowed = allowed_for(user)
    if allowed.skills is None:
        return ""
    lines = []
    for catalog in catalogs_for(user):
        missing = [name for name in catalog.skills if not allowed.skill(name)]
        missing += [slug for slug in catalog.tools if not allowed.tool(slug)]
        if missing:
            lines.append(f"- {catalog.name}: {', '.join(dict.fromkeys(missing))}")
    if not lines:
        return ""
    return "\n".join(
        [
            "## Catalogs that are off",
            "The user limited this session to the catalogs they selected. "
            "Everything in the skill index above and in `list_tools` is available "
            "now. Each catalog below is off and would add only the items listed "
            "next to it. If a request needs one of those items, do not say Tonina "
            "cannot do it and do not improvise: name the catalog and tell the user "
            "to turn it on in Settings → Catalogs. Otherwise do not mention them.",
            "",
            *lines,
        ]
    )


def tools_needed_by_anyone() -> set[str] | None:
    """Tool slugs in some active user's catalogs; None when a user has everything."""
    from django.contrib.auth import get_user_model

    needed: set[str] = set()
    for user in get_user_model().objects.filter(is_active=True):
        tools = allowed_for(user).tools
        if tools is None:
            return None
        needed |= tools
    return needed
