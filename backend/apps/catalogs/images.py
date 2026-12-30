"""Disk space used by tool images: sizes, download in advance, and removal."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings

from apps.runs.models import AnalysisRun, RunStep
from apps.tool_catalog.models import ToolVersion
from apps.tool_catalog.services import current_versions
from services.podman import LocalImage, PodmanClient, PodmanError

from .services import CatalogError, tools_needed_by_anyone

logger = logging.getLogger(__name__)

# Only Tonina's own images can be removed; general ones (python) are shared
# with whatever else runs on the host.
_REMOVABLE_PREFIX = "docker.io/dnalinux/"

# Downloads run one at a time. Their state is per process and lost on restart,
# which only means the user has to ask again.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="image-pull")
_lock = threading.Lock()
_pulls: dict[str, dict] = {}


def _busy_refs() -> set[str]:
    """Images of analyses that are queued or running."""
    steps = RunStep.objects.filter(
        run__status__in=[AnalysisRun.Status.QUEUED, AnalysisRun.Status.RUNNING]
    ).select_related("tool_version")
    return {PodmanClient.qualify_image_ref(step.tool_version.pinned_ref) for step in steps}


def _known_images(on_disk: list[LocalImage]) -> list[dict]:
    """Images of the tool catalog that are current or on disk.

    `names` are the names Tonina gave the image on disk. Only those may be
    removed: the same image can have other tags that belong to someone else.
    """
    qualify = PodmanClient.qualify_image_ref
    current: dict[str, set[str]] = {}
    current_tags = set()
    for version in current_versions():
        current.setdefault(qualify(version.pinned_ref), set()).add(version.tool.slug)
        current_tags.add(qualify(version.image_ref))

    current_images = {i for i in on_disk if current.keys() & i.digests}
    known: dict[str, dict] = {}
    repositories = set()
    for version in ToolVersion.objects.all():
        ref, tag = qualify(version.pinned_ref), qualify(version.image_ref)
        repositories.add(qualify(version.image_repository))
        image = next((i for i in on_disk if ref in i.digests | i.names), None)
        if image is None and tag not in current_tags:
            # An older version whose tag has moved since it was pinned.
            image = next((i for i in on_disk if tag in i.names), None)
        if ref in current or (image and image not in current_images):
            known[ref] = {
                "label": tag,
                "tools": current.get(ref, set()),
                "size": image.size if image else None,
                "names": sorted(image.names & {ref, tag}) if image else [],
            }

    # Copies pulled for a digest that the catalog has replaced since.
    for image in set(on_disk) - current_images:
        for name in image.names:
            repository, _, digest = name.partition("@")
            if digest and repository in repositories and name not in known:
                known[name] = {
                    "label": f"{repository} (replaced version)",
                    "tools": set(),
                    "size": image.size,
                    "names": [name],
                }
    return [{"ref": ref, **item} for ref, item in sorted(known.items())]


def _survey(client: PodmanClient) -> list[dict]:
    needed = tools_needed_by_anyone()
    figures = PodmanClient.qualify_image_ref(
        f"{settings.DNALINUX_FIGURES_IMAGE}@{settings.DNALINUX_FIGURES_DIGEST}"
    )
    in_use = _busy_refs() | {figures}
    with _lock:
        pulls = {ref: dict(state) for ref, state in _pulls.items()}
    items = _known_images(client.list_images())
    for item in items:
        pull = pulls.get(item["ref"], {})
        unused = not item["tools"] or (
            needed is not None and not item["tools"] & needed
        )
        item["removable"] = (
            bool(item["names"])
            and unused
            and item["ref"] not in in_use
            and pull.get("status") != "downloading"
            and item["ref"].startswith(_REMOVABLE_PREFIX)
        )
        item["download_status"] = pull.get("status")
        item["download_error"] = pull.get("error", "")
    return items


def image_report(client: PodmanClient | None = None) -> list[dict]:
    """Every image the tool catalog knows that is current or on disk."""
    return [
        {
            "ref": item["ref"],
            "label": item["label"],
            "tools": sorted(item["tools"]),
            "downloaded": item["size"] is not None,
            "size_bytes": item["size"],
            "removable": item["removable"],
            "download_status": item["download_status"],
            "download_error": item["download_error"],
        }
        for item in _survey(client or PodmanClient())
    ]


def _pull(ref: str) -> None:
    try:
        PodmanClient().pull(ref)
    except Exception as exc:  # noqa: BLE001 - shown to the user
        logger.warning("Could not download %s: %s", ref, exc)
        with _lock:
            _pulls[ref] = {"status": "failed", "error": str(exc)[:300]}
    else:
        with _lock:
            _pulls.pop(ref, None)


def download_images(tools: set[str]) -> list[str]:
    """Queue the images of these tools that are not on disk yet."""
    refs = [
        item["ref"]
        for item in image_report()
        if not item["downloaded"]
        and item["download_status"] != "downloading"
        and tools & set(item["tools"])
    ]
    for ref in refs:
        with _lock:
            _pulls[ref] = {"status": "downloading"}
        _executor.submit(_pull, ref)
    return refs


def remove_images(refs: list[str]) -> dict:
    """Remove the given images, re-checking that each is still unused."""
    client = PodmanClient()
    names = {
        item["ref"]: item["names"] for item in _survey(client) if item["removable"]
    }
    blocked = [ref for ref in refs if ref not in names]
    if blocked:
        raise CatalogError(f"Still in use, so nothing was removed: {', '.join(blocked)}.")
    removed, failed = [], []
    for ref in refs:
        try:
            for name in names[ref]:
                client.remove_image(name)
            removed.append(ref)
        except PodmanError as exc:
            failed.append({"ref": ref, "error": str(exc)[:300]})
    return {"removed": removed, "failed": failed}
