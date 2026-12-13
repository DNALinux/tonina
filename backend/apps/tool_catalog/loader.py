"""Load the versioned tool catalog fixture into the database."""
from pathlib import Path

import yaml
from django.conf import settings
from django.db import transaction

from .models import ToolDefinition, ToolVersion

REQUIRED_VERSION_FIELDS = {
    "version",
    "display_name",
    "image",
    "tag",
    "adapter",
    "parameters_schema",
    "slots",
    "output_groups",
    "resources",
}


class CatalogError(Exception):
    pass


def _validate_version(tool_slug: str, version: dict):
    missing = REQUIRED_VERSION_FIELDS - set(version)
    if missing:
        raise CatalogError(
            f"{tool_slug}: version is missing fields {sorted(missing)}"
        )
    status = version.get("support_status", "available")
    if status not in {choice[0] for choice in ToolVersion.SupportStatus.choices}:
        raise CatalogError(f"{tool_slug}: invalid support_status {status!r}")
    if status == ToolVersion.SupportStatus.AVAILABLE and not version.get("digest"):
        raise CatalogError(f"{tool_slug}: available versions need a pinned digest")


def load_catalog(path: str | Path | None = None) -> dict:
    catalog_path = Path(path or settings.DNALINUX_CATALOG_PATH)
    if not catalog_path.exists():
        raise CatalogError(f"Catalog fixture not found: {catalog_path}")

    with catalog_path.open(encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)
    if not isinstance(payload, dict) or not isinstance(payload.get("tools"), list):
        raise CatalogError("Catalog must contain a 'tools' list.")

    revision = str(payload.get("catalog_revision", "")).strip()
    if not revision:
        raise CatalogError("Catalog must declare catalog_revision.")

    created = 0
    updated = 0
    with transaction.atomic():
        for tool_data in payload["tools"]:
            slug = tool_data.get("slug")
            if not slug:
                raise CatalogError("Every tool needs a slug.")
            tool, _ = ToolDefinition.objects.update_or_create(
                slug=slug,
                defaults={
                    "name": tool_data.get("name", slug),
                    "category": tool_data.get("category", ""),
                    "description": tool_data.get("description", ""),
                },
            )
            for version_data in tool_data.get("versions", []):
                _validate_version(slug, version_data)
                _, was_created = ToolVersion.objects.update_or_create(
                    tool=tool,
                    version=str(version_data["version"]),
                    defaults={
                        "display_name": version_data["display_name"],
                        "image_repository": version_data["image"],
                        "image_tag": str(version_data["tag"]),
                        "image_digest": version_data.get("digest", ""),
                        "upstream_version": version_data.get("upstream_version", ""),
                        "adapter": version_data["adapter"],
                        "parameter_schema": version_data["parameters_schema"],
                        "slots": version_data["slots"],
                        "output_groups": version_data["output_groups"],
                        "resources": version_data["resources"],
                        "network": bool(version_data.get("network", False)),
                        "smoke_command": version_data.get("smoke_command", []),
                        "support_status": version_data.get(
                            "support_status", ToolVersion.SupportStatus.AVAILABLE
                        ),
                        "catalog_revision": revision,
                    },
                )
                if was_created:
                    created += 1
                else:
                    updated += 1

    return {
        "catalog_revision": revision,
        "created": created,
        "updated": updated,
        "tools": len(payload["tools"]),
    }
