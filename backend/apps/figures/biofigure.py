"""Trusted BioFigure helpers used around submitted figure renders.

Only fixed upstream commands run here: preparation, Design Spec validation,
data profiling, reference-catalog search, and reading allowlisted reference
files. Draft entrypoints are never executed by these helpers.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import tempfile
import uuid
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from apps.figures import sandbox
from services.errors import PathNotFound
from services.paths import resolve_workspace_path

from .config import FigureError, runtime_config
from .drafts import DESIGN_SPEC_FILE, REQUEST_FILE, DraftError, draft_snapshot, input_snapshot
from .models import FigureWorkflow


class BioFigureToolError(FigureError):
    pass


_REFERENCE_ROOT_PREFIXES = (
    "references/",
    "schemas/",
    "examples/portable/",
    "patterns/",
)
_REFERENCE_FILES = ("SKILL.md", "manifest.yaml", "renderer-registry.yaml")
_REFERENCE_ROOTS = _REFERENCE_ROOT_PREFIXES
_REFERENCE_EXTS = {
    ".md",
    ".yaml",
    ".yml",
    ".json",
    ".r",
    ".py",
    ".csv",
    ".tsv",
    ".txt",
}
_GROUP_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_. -]{0,63}$")


def _state_root() -> Path:
    root = Path(settings.DNALINUX_FIGURES_STATE_DIR).expanduser()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def _validate_reference_path(raw: str) -> str:
    value = str(raw or "").strip()
    if value in _REFERENCE_FILES:
        return value
    if not value or value.startswith("/") or "\\" in value or "\x00" in value:
        raise BioFigureToolError("Reference path is invalid.")
    normalized = posixpath.normpath(value)
    if normalized.startswith("..") or normalized.startswith("/"):
        raise BioFigureToolError("Reference path escapes the BioFigure tree.")
    if not normalized.startswith(_REFERENCE_ROOTS):
        raise BioFigureToolError(
            "Only references/, schemas/, examples/portable/, patterns/, "
            "manifest.yaml, renderer-registry.yaml, and SKILL.md are readable."
        )
    if Path(normalized).suffix.lower() not in _REFERENCE_EXTS:
        raise BioFigureToolError("Reference file is not a supported text type.")
    return normalized


def _run(
    argv: list[str],
    *,
    mounts: bool = True,
    timeout: int | None = None,
    paths: sandbox.SandboxPaths | None = None,
    log_limit: int | None = None,
) -> sandbox.SandboxResult:
    from services.podman import PodmanClient

    image, _ = sandbox.ensure_pinned_image(PodmanClient())
    own = paths is None
    if own:
        root = _state_root() / "tmp" / uuid.uuid4().hex
        paths = sandbox.make_paths(root)
    try:
        return sandbox.run_isolated(
            paths,
            image=image,
            argv=argv,
            timeout_seconds=timeout
            or settings.DNALINUX_FIGURES_PREFLIGHT_TIMEOUT_SECONDS,
            memory_gb=min(2.0, float(settings.DNALINUX_FIGURES_MEMORY_GB)),
            cpus=1.0,
            mount_draft=mounts,
            mount_input=mounts,
            log_limit=log_limit,
        )
    finally:
        if own:
            sandbox.remove_tree(paths.root)


def _read_receipt(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _same_preparation(fresh: dict | None, stored: dict | None) -> bool:
    """Return True when two receipts came from the same deterministic plan.

    BioFigure assigns each preparation invocation a random invocation_id and
    derives preparation_id from it, so re-running prepare on an unchanged
    request yields the same planning_id but a different preparation_id. The
    receipt bound by the Design Spec must stay stable across validation and the
    worker run; planning_id identifies the deterministic content.
    """
    if not isinstance(fresh, dict) or not isinstance(stored, dict):
        return False
    planning_id = fresh.get("planning_id")
    preparation_id = stored.get("preparation_id")
    return (
        fresh.get("status") == "PREFLIGHT_COMPLETE"
        and stored.get("status") == "PREFLIGHT_COMPLETE"
        and isinstance(planning_id, str)
        and bool(planning_id)
        and stored.get("planning_id") == planning_id
        and isinstance(preparation_id, str)
        and len(preparation_id) == 64
    )


def preflight_files(
    paths: sandbox.SandboxPaths, *, preparation_receipt: dict | None = None
) -> dict:
    """Run trusted preparation/spec checks against an already staged tree."""
    steps = []
    prep = _run(
        [
            "python3",
            "/opt/biofigure/scripts/prepare_figure.py",
            "/ftmp/draft/request.yaml",
            "--output",
            "/ftmp/results/preparation.json",
        ],
        paths=paths,
    )
    prep_file = paths.work / "results" / "preparation.json"
    # prepare_figure.py exits non-zero for INVALID_REQUEST/NEEDS_SPEC but still
    # writes a receipt whose ``errors`` explain why. Keep those diagnostics so
    # the assistant gets actionable validation feedback instead of a bare
    # INVALID_REQUEST summary.
    fresh_receipt = _read_receipt(prep_file)
    prep_status = (
        str(fresh_receipt.get("status", "")) if fresh_receipt is not None else ""
    )
    receipt = fresh_receipt
    if _same_preparation(fresh_receipt, preparation_receipt):
        receipt = preparation_receipt
    prep_log = prep.log
    if fresh_receipt is not None and isinstance(fresh_receipt.get("errors"), list):
        error_lines = [str(item) for item in fresh_receipt["errors"] if str(item).strip()]
        if error_lines:
            prep_log = (
                (prep_log.rstrip() + "\n" + "\n".join(error_lines)).strip()
            )
    steps.append(
        {
            "name": "prepare",
            "exit_code": prep.exit_code,
            "status": prep_status,
            "log_tail": prep_log[-8000:],
            "timed_out": prep.timed_out,
        }
    )
    validation = None
    if prep.exit_code == 0:
        receipt_path = prep_file
        if receipt is not None and receipt is not fresh_receipt:
            bound = paths.work / "preparation-bound.json"
            bound.write_text(
                json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
            )
            receipt_path = bound
        validation = _run(
            [
                "python3",
                "/opt/biofigure/scripts/validate_design_spec.py",
                "/ftmp/draft/design-spec.yaml",
                "--preparation-receipt",
                "/ftmp/" + receipt_path.relative_to(paths.work).as_posix(),
            ],
            paths=paths,
        )
        steps.append(
            {
                "name": "validate_design_spec",
                "exit_code": validation.exit_code,
                "status": "PASS" if validation.exit_code == 0 else "FAIL",
                "log_tail": validation.log[-8000:],
                "timed_out": validation.timed_out,
            }
        )
    ready = (
        prep.exit_code == 0
        and prep_status == "PREFLIGHT_COMPLETE"
        and validation is not None
        and validation.exit_code == 0
    )
    result = {
        "status": "passed" if ready else "failed",
        "ok": ready,
        "preparation_status": prep_status,
        "steps": steps,
        "validated_at": timezone.now().isoformat(),
    }
    if isinstance(receipt, dict):
        result["preparation_id"] = receipt.get("preparation_id")
        result["preparation_receipt"] = receipt
    if fresh_receipt is not None and isinstance(fresh_receipt.get("errors"), list):
        result["errors"] = [str(item) for item in fresh_receipt["errors"]]
    return result


def validate_workflow(workflow: FigureWorkflow) -> dict:
    """Run BioFigure's trusted preparation and Design Spec checks."""
    runtime_config()
    files = list(workflow.draft_files.order_by("path"))
    paths_by_name = {item.path: item for item in files}
    if REQUEST_FILE not in paths_by_name or DESIGN_SPEC_FILE not in paths_by_name:
        raise DraftError("request.yaml and design-spec.yaml are required for validation.")
    inputs = input_snapshot(workflow)

    root = _state_root() / "validation" / uuid.uuid4().hex
    paths = sandbox.make_paths(root)
    try:
        sandbox.stage_draft(paths, draft_snapshot(workflow))
        sandbox.stage_inputs(paths, workflow.workspace, inputs)
        stored = (
            workflow.preparation_receipt
            if isinstance(workflow.preparation_receipt, dict)
            and workflow.preparation_receipt
            else None
        )
        result = preflight_files(paths, preparation_receipt=stored)
    finally:
        sandbox.remove_tree(root)

    result["draft_manifest"] = {item.path: item.sha256 for item in files}
    result["input_manifest"] = {
        str(item["file_id"]): item["sha256"] for item in inputs
    }
    workflow.last_validation = result
    workflow.last_validated_at = timezone.now()
    update_fields = ["last_validation", "last_validated_at", "updated_at"]
    receipt = result.get("preparation_receipt")
    if isinstance(receipt, dict) and receipt:
        workflow.preparation_receipt = receipt
        update_fields.append("preparation_receipt")
    workflow.save(update_fields=update_fields)
    return result


def profile_data(
    workspace, file_id, *, group: str | None = None, unit: str | None = None
) -> str:
    from apps.files.models import WorkspaceFile

    runtime_config()
    try:
        file_obj = WorkspaceFile.objects.get(pk=file_id, workspace=workspace)
        rel, host = resolve_workspace_path(workspace, file_obj.path, must_exist=True)
    except (WorkspaceFile.DoesNotExist, PathNotFound, ValueError, TypeError) as exc:
        raise BioFigureToolError("Data file not found in this workspace.") from exc
    if not host.is_file():
        raise BioFigureToolError("Data profile input must be a regular file.")
    if host.stat().st_size > settings.DNALINUX_FIGURES_MAX_INPUT_BYTES:
        raise BioFigureToolError("Data file exceeds the workflow input size limit.")
    for label, value in (("group", group), ("unit", unit)):
        if value and not _GROUP_RE.fullmatch(str(value)):
            raise BioFigureToolError(f"{label} must be a column name.")
    root = _state_root() / "tmp" / uuid.uuid4().hex
    paths = sandbox.make_paths(root)
    try:
        (paths.sealed_input / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(host, paths.sealed_input / rel)
        sandbox.seal_tree(paths.sealed_input)
        argv = [
            "python3",
            "/opt/biofigure/scripts/profile_figure_data.py",
            f"/ftmp/input/{rel}",
        ]
        if group:
            argv.extend(["--group", str(group)])
        if unit:
            argv.extend(["--unit", str(unit)])
        result = _run(argv, paths=paths, timeout=300)
        if result.exit_code != 0:
            raise BioFigureToolError(result.log[-8000:] or "Data profiling failed.")
        return result.log
    finally:
        sandbox.remove_tree(root)


def search_catalog(query: str, *, figure_type: str = "", limit: int = 5) -> str:
    runtime_config()
    query = str(query or "").strip()
    if not query or len(query) > 300 or "\x00" in query:
        raise BioFigureToolError("query must be 1-300 characters.")
    if figure_type and (
        len(figure_type) > 120 or "\x00" in figure_type or "\n" in figure_type
    ):
        raise BioFigureToolError("type is invalid.")
    limit = max(1, min(int(limit), 20))
    argv = ["biofigure", "find", "--query", query, "--limit", str(limit)]
    if figure_type:
        argv.extend(["--type", figure_type])
    result = _run(argv, mounts=False, timeout=120)
    if result.exit_code != 0:
        raise BioFigureToolError(
            result.log[-8000:] or "BioFigure catalog search failed."
        )
    return result.log


def _reference_cache_path(runtime, rel: str) -> Path:
    digest = runtime.image_digest.replace(":", "_")
    return _state_root() / "reference-cache" / digest / rel


def read_reference(raw_path: str) -> str:
    runtime = runtime_config()
    rel = _validate_reference_path(raw_path)
    cache = _reference_cache_path(runtime, rel)
    if cache.is_file():
        return cache.read_text(encoding="utf-8", errors="replace")
    size = _run(["stat", "-c", "%s", f"/opt/biofigure/{rel}"], mounts=False, timeout=120)
    if size.exit_code != 0:
        raise BioFigureToolError(size.log[-2000:] or "Reference file was not found.")
    try:
        byte_size = int(size.log.strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise BioFigureToolError("Reference file size could not be read.") from exc
    if byte_size > 512 * 1024:
        raise BioFigureToolError("Reference file is too large to read through this tool.")
    result = _run(
        ["cat", f"/opt/biofigure/{rel}"],
        mounts=False,
        timeout=120,
        log_limit=byte_size + 4096,
    )
    if result.exit_code != 0:
        raise BioFigureToolError(result.log[-2000:] or "Reference file was not found.")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(result.log, encoding="utf-8")
    os.chmod(cache, 0o600)
    return result.log


def list_references() -> list[str]:
    runtime = runtime_config()
    cache = _state_root() / "reference-cache" / runtime.image_digest.replace(":", "_")
    cache.mkdir(parents=True, exist_ok=True)
    listing = cache / ".list-v2.txt"
    if listing.is_file():
        return [line for line in listing.read_text().splitlines() if line]
    result = _run(
        [
            "find",
            "/opt/biofigure/references",
            "/opt/biofigure/schemas",
            "/opt/biofigure/examples/portable",
            "/opt/biofigure/patterns",
            "/opt/biofigure/manifest.yaml",
            "/opt/biofigure/renderer-registry.yaml",
            "-type",
            "f",
            "-size",
            "-512k",
        ],
        mounts=False,
        timeout=120,
        log_limit=512 * 1024,
    )
    if result.exit_code != 0:
        raise BioFigureToolError(result.log[-2000:] or "Could not list references.")
    items = ["SKILL.md"]
    for line in result.log.splitlines():
        if not line.startswith("/opt/biofigure/"):
            continue
        rel = line[len("/opt/biofigure/") :]
        if Path(rel).suffix.lower() not in _REFERENCE_EXTS and rel not in _REFERENCE_FILES:
            continue
        if rel.startswith(_REFERENCE_ROOTS) or rel in _REFERENCE_FILES:
            items.append(rel)
    items = sorted(set(items))[:1000]
    listing.write_text("\n".join(items) + "\n", encoding="utf-8")
    return items
