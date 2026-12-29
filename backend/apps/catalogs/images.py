"""Disk space used by tool images: sizes, download in advance, and removal."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings

from apps.runs.models import AnalysisRun, RunStep
from apps.tool_catalog.models import ToolVersion
from apps.tool_catalog.services import current_versions
from services.podman import PodmanClient, PodmanError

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
    return {PodmanClient.qualify_image_ref(step.tool_version.image_ref) for step in steps}


def image_report(client: PodmanClient | None = None) -> list[dict]:
    """Every image the tool catalog knows that is current or on disk."""
    client = client or PodmanClient()
    qualify = PodmanClient.qualify_image_ref
    on_disk = client.list_images()
    needed = tools_needed_by_anyone()
    busy = _busy_refs()
    figures = qualify(
        f"{settings.DNALINUX_FIGURES_IMAGE}:{settings.DNALINUX_FIGURES_TAG}"
    )
    current: dict[str, set[str]] = {}
    for version in current_versions():
        current.setdefault(qualify(version.image_ref), set()).add(version.tool.slug)
    known = {
        qualify(f"{repository}:{tag}")
        for repository, tag in ToolVersion.objects.values_list(
            "image_repository", "image_tag"
        ).distinct()
    }
    with _lock:
        pulls = {ref: dict(state) for ref, state in _pulls.items()}
    report = []
    for ref in sorted(known):
        tools = current.get(ref, set())
        size = on_disk.get(ref)
        if not tools and size is None:
            continue
        unused = not tools or (needed is not None and not tools & needed)
        pull = pulls.get(ref, {})
        report.append(
            {
                "ref": ref,
                "tools": sorted(tools),
                "downloaded": size is not None,
                "size_bytes": size,
                "removable": (
                    size is not None
                    and unused
                    and ref not in busy
                    and ref != figures
                    and pull.get("status") != "downloading"
                    and ref.startswith(_REMOVABLE_PREFIX)
                ),
                "download_status": pull.get("status"),
                "download_error": pull.get("error", ""),
            }
        )
    return report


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
    removable = {item["ref"] for item in image_report(client) if item["removable"]}
    blocked = [ref for ref in refs if ref not in removable]
    if blocked:
        raise CatalogError(f"Still in use, so nothing was removed: {', '.join(blocked)}.")
    removed, failed = [], []
    for ref in refs:
        try:
            client.remove_image(ref)
            removed.append(ref)
        except PodmanError as exc:
            failed.append({"ref": ref, "error": str(exc)[:300]})
    return {"removed": removed, "failed": failed}
