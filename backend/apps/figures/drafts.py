"""Draft authoring, sealing, approval, and review state transitions.

Draft files live only in this app's database. Sealing hashes them and the
selected input files; approval binds a run to those exact bytes. Nothing here
starts a container.
"""
from __future__ import annotations

import hashlib
import posixpath
import re
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.files.models import WorkspaceFile
from apps.workspaces.models import Workspace
from services.errors import InvalidPath, PathNotFound
from services.paths import normalize_relative_path, resolve_workspace_path

from .config import FigureError, ensure_enabled, limits, runtime_config
from .models import (
    FigureDraftFile,
    FigureInput,
    FigureRevision,
    FigureReview,
    FigureRun,
    FigureWorkflow,
)

REQUEST_FILE = "request.yaml"
DESIGN_SPEC_FILE = "design-spec.yaml"
ENTRYPOINTS = {
    "render.R": ("Rscript", "R"),
    "render.py": ("/opt/biofigure-venv/bin/python", "Python"),
}
_DRAFT_EXTENSIONS = {".r", ".py", ".yaml", ".yml", ".json", ".csv", ".tsv", ".md", ".txt"}
_RESERVED_ROOTS = {"input", "results", "draft"}
_ROLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")


class DraftError(FigureError):
    pass


class ApprovalError(FigureError):
    pass


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_file(path: Path, *, max_bytes: int | None = None) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if max_bytes is not None and size > max_bytes:
                raise DraftError(
                    f"Input exceeds the {max_bytes}-byte workflow limit."
                )
            digest.update(chunk)
    return digest.hexdigest(), size


def _normalize_draft_path(raw) -> str:
    try:
        rel = normalize_relative_path(raw, allow_empty=False)
    except InvalidPath as exc:
        raise DraftError(str(exc)) from exc
    if len(rel) > 200:
        raise DraftError("Draft file paths must be at most 200 characters.")
    parts = rel.split("/")
    if len(parts) > 4:
        raise DraftError("Draft files may be nested at most three directories deep.")
    if parts[0] in _RESERVED_ROOTS:
        raise DraftError(
            "Draft paths cannot start with input/, results/, or draft/."
        )
    suffix = Path(rel).suffix.lower()
    if suffix not in _DRAFT_EXTENSIONS:
        raise DraftError(
            "Draft files must be text: .R, .py, .yaml, .yml, .json, .csv, "
            ".tsv, .md, or .txt."
        )
    return rel


def create_workflow(
    workspace: Workspace,
    user,
    goal: str,
    *,
    conversation=None,
) -> FigureWorkflow:
    ensure_enabled()
    goal = (goal or "").strip()
    if not goal:
        raise DraftError("goal is required.")
    if len(goal) > 2000:
        raise DraftError("goal must be at most 2000 characters.")
    if conversation is not None and conversation.workspace_id != workspace.id:
        raise DraftError("The conversation does not belong to that workspace.")
    return FigureWorkflow.objects.create(
        workspace=workspace,
        user=user,
        conversation=conversation,
        goal=goal,
    )


def _draft_mutable(workflow: FigureWorkflow) -> None:
    if workflow.status == FigureWorkflow.Status.ACCEPTED:
        raise DraftError("Accepted workflows are closed; create a new workflow.")


def _supersede_proposed(workflow: FigureWorkflow) -> None:
    workflow.revisions.filter(
        status=FigureRevision.Status.PROPOSED
    ).update(status=FigureRevision.Status.SUPERSEDED)


def _invalidate_validation(workflow: FigureWorkflow) -> None:
    workflow.last_validation = {}
    workflow.last_validated_at = None
    workflow.status = FigureWorkflow.Status.DRAFT


def write_draft_file(workflow: FigureWorkflow, path: str, content: str) -> FigureDraftFile:
    ensure_enabled()
    _draft_mutable(workflow)
    rel = _normalize_draft_path(path)
    if not isinstance(content, str):
        raise DraftError("content must be a string.")
    if "\x00" in content:
        raise DraftError("content cannot contain NUL bytes.")
    data = content.encode("utf-8")
    if len(data) > settings.DNALINUX_FIGURES_MAX_DRAFT_FILE_BYTES:
        raise DraftError(
            f"File exceeds the {settings.DNALINUX_FIGURES_MAX_DRAFT_FILE_BYTES}-byte limit."
        )

    existing = list(workflow.draft_files.exclude(path=rel))
    total = sum(item.size_bytes for item in existing) + len(data)
    if len(existing) + 1 > settings.DNALINUX_FIGURES_MAX_DRAFT_FILES:
        raise DraftError(
            f"A workflow may contain at most {settings.DNALINUX_FIGURES_MAX_DRAFT_FILES} files."
        )
    if total > settings.DNALINUX_FIGURES_MAX_DRAFT_TOTAL_BYTES:
        raise DraftError("Draft total size exceeds the workflow limit.")

    with transaction.atomic():
        _supersede_proposed(workflow)
        obj, _ = FigureDraftFile.objects.update_or_create(
            workflow=workflow,
            path=rel,
            defaults={
                "content": content,
                "sha256": _sha256(data),
                "size_bytes": len(data),
            },
        )
        _invalidate_validation(workflow)
        workflow.save(
            update_fields=["last_validation", "last_validated_at", "status", "updated_at"]
        )
    return obj


def delete_draft_file(workflow: FigureWorkflow, path: str) -> None:
    ensure_enabled()
    _draft_mutable(workflow)
    rel = _normalize_draft_path(path)
    with transaction.atomic():
        _supersede_proposed(workflow)
        deleted, _ = workflow.draft_files.filter(path=rel).delete()
        if not deleted:
            raise DraftError(f"Draft file {rel!r} does not exist.")
        _invalidate_validation(workflow)
        workflow.save(
            update_fields=["last_validation", "last_validated_at", "status", "updated_at"]
        )


def attach_input(
    workflow: FigureWorkflow, file_id, *, role: str = "data"
) -> FigureInput:
    ensure_enabled()
    _draft_mutable(workflow)
    normalized_role = str(role or "data").strip()
    if not _ROLE_RE.fullmatch(normalized_role):
        raise DraftError("role must be a short alphanumeric label.")
    try:
        file_obj = WorkspaceFile.objects.get(
            pk=file_id, workspace=workflow.workspace
        )
    except (WorkspaceFile.DoesNotExist, ValueError, TypeError) as exc:
        raise DraftError("Input file not found in this workspace.") from exc
    if file_obj.lifecycle != WorkspaceFile.Lifecycle.PRESENT:
        raise DraftError("Input file is missing from the workspace.")
    try:
        rel, host = resolve_workspace_path(
            workflow.workspace, file_obj.path, must_exist=True
        )
    except (InvalidPath, PathNotFound) as exc:
        raise DraftError(f"Input file is unavailable: {exc}") from exc
    if not host.is_file():
        raise DraftError("Only regular files can be attached as inputs.")
    size = host.stat().st_size
    if size > settings.DNALINUX_FIGURES_MAX_INPUT_BYTES:
        raise DraftError("Input file exceeds the workflow input size limit.")

    with transaction.atomic():
        _supersede_proposed(workflow)
        obj, _ = FigureInput.objects.update_or_create(
            workflow=workflow,
            file_id=file_obj.id,
            defaults={
                "workspace_file": file_obj,
                "path": rel,
                "role": normalized_role,
                "size_bytes": size,
            },
        )
        _invalidate_validation(workflow)
        workflow.save(
            update_fields=["last_validation", "last_validated_at", "status", "updated_at"]
        )
    return obj


def detach_input(workflow: FigureWorkflow, file_id) -> None:
    ensure_enabled()
    _draft_mutable(workflow)
    with transaction.atomic():
        deleted, _ = workflow.inputs.filter(file_id=file_id).delete()
        if not deleted:
            raise DraftError("The input is not attached to this workflow.")
        _supersede_proposed(workflow)
        _invalidate_validation(workflow)
        workflow.save(
            update_fields=["last_validation", "last_validated_at", "status", "updated_at"]
        )


def draft_snapshot(workflow: FigureWorkflow) -> list[dict]:
    return [
        {
            "path": item.path,
            "content": item.content,
            "sha256": item.sha256,
            "size_bytes": item.size_bytes,
        }
        for item in workflow.draft_files.order_by("path")
    ]


def input_snapshot(workflow: FigureWorkflow) -> list[dict]:
    snapshot = []
    for item in workflow.inputs.order_by("path", "file_id"):
        file_obj = item.workspace_file
        if file_obj is None:
            raise DraftError(
                f"Attached input {item.path!r} no longer exists; reattach it."
            )
        try:
            rel, host = resolve_workspace_path(
                workflow.workspace, file_obj.path, must_exist=True
            )
        except (InvalidPath, PathNotFound) as exc:
            raise DraftError(f"Attached input {item.path!r} is unavailable: {exc}") from exc
        if not host.is_file():
            raise DraftError(f"Attached input {item.path!r} is not a regular file.")
        sha, size = hash_file(host, max_bytes=settings.DNALINUX_FIGURES_MAX_INPUT_BYTES)
        snapshot.append(
            {
                "file_id": str(file_obj.id),
                "path": rel,
                "role": item.role,
                "size_bytes": size,
                "sha256": sha,
                "container_path": f"/ftmp/input/{rel}",
            }
        )
    return snapshot


def _entrypoint(files: list[FigureDraftFile]) -> tuple[str, str, str]:
    paths = {item.path for item in files}
    missing = [
        name
        for name in (REQUEST_FILE, DESIGN_SPEC_FILE)
        if name not in paths
    ]
    if missing:
        raise DraftError(f"Missing required draft file(s): {', '.join(missing)}.")
    entries = [name for name in ENTRYPOINTS if name in paths]
    if len(entries) != 1:
        raise DraftError(
            "Draft must contain exactly one entrypoint: render.R or render.py."
        )
    entry = entries[0]
    interpreter, language = ENTRYPOINTS[entry]
    return entry, interpreter, language


def submit_for_approval(workflow: FigureWorkflow) -> FigureRevision:
    ensure_enabled()
    runtime = runtime_config()
    _draft_mutable(workflow)
    files = list(workflow.draft_files.order_by("path"))
    if not files:
        raise DraftError("The draft is empty.")
    entrypoint, interpreter, language = _entrypoint(files)
    validation = workflow.last_validation or {}
    if validation.get("status") != "passed":
        raise DraftError(
            "Run validation successfully before submitting this revision for approval."
        )
    inputs = input_snapshot(workflow)
    files_manifest = {item.path: item.sha256 for item in files}
    input_manifest = {str(item["file_id"]): item["sha256"] for item in inputs}
    if (
        validation.get("draft_manifest") != files_manifest
        or validation.get("input_manifest") != input_manifest
    ):
        raise DraftError(
            "Draft files or attached inputs changed since validation; validate again."
        )

    with transaction.atomic():
        _supersede_proposed(workflow)
        number = (
            workflow.revisions.order_by("-number").values_list("number", flat=True).first()
            or 0
        ) + 1
        revision = FigureRevision.objects.create(
            workflow=workflow,
            number=number,
            files=[
                {
                    "path": item.path,
                    "content": item.content,
                    "sha256": item.sha256,
                    "size_bytes": item.size_bytes,
                }
                for item in files
            ],
            inputs=inputs,
            entrypoint=entrypoint,
            interpreter=interpreter,
            validation=validation,
            image_repository=runtime.image_repository,
            image_tag=runtime.image_tag,
            image_digest=runtime.image_digest,
            limits=limits(),
        )
        workflow.status = FigureWorkflow.Status.AWAITING_APPROVAL
        workflow.save(update_fields=["status", "updated_at"])
    return revision


def _verify_revision_inputs(revision: FigureRevision) -> None:
    for item in revision.inputs:
        if item.get("role") == "data" and not item.get("file_id"):
            raise ApprovalError("Revision contains an invalid input descriptor.")
        try:
            file_obj = WorkspaceFile.objects.get(
                pk=item["file_id"], workspace=revision.workflow.workspace
            )
        except (WorkspaceFile.DoesNotExist, KeyError, ValueError, TypeError) as exc:
            raise ApprovalError(
                f"Input {item.get('path', '?')!r} no longer exists; create a new revision."
            ) from exc
        try:
            rel, host = resolve_workspace_path(
                revision.workflow.workspace, file_obj.path, must_exist=True
            )
        except (InvalidPath, PathNotFound) as exc:
            raise ApprovalError(f"Input {item.get('path', '?')!r} is unavailable.") from exc
        if rel != item.get("path") or not host.is_file():
            raise ApprovalError(
                f"Input {item.get('path', '?')!r} moved or changed; create a new revision."
            )
        sha, size = hash_file(
            host, max_bytes=settings.DNALINUX_FIGURES_MAX_INPUT_BYTES
        )
        if sha != item.get("sha256") or size != item.get("size_bytes"):
            raise ApprovalError(
                f"Input {item.get('path', '?')!r} changed after submission; "
                "create a new revision and approve it."
            )


def approve_revision(revision: FigureRevision, user) -> FigureRun:
    ensure_enabled()
    runtime_config()
    with transaction.atomic():
        revision = (
            FigureRevision.objects.select_for_update()
            .select_related("workflow__workspace", "workflow__user")
            .get(pk=revision.pk)
        )
        workflow = revision.workflow
        if workflow.user_id != user.id:
            raise ApprovalError("Only the workflow owner can approve it.")
        if revision.status != FigureRevision.Status.PROPOSED:
            raise ApprovalError("Only a proposed revision can be approved.")
        _verify_revision_inputs(revision)
        revision.status = FigureRevision.Status.APPROVED
        revision.approved_at = timezone.now()
        revision.approved_by = user
        revision.save(update_fields=["status", "approved_at", "approved_by"])
        workflow.status = FigureWorkflow.Status.APPROVED
        workflow.save(update_fields=["status", "updated_at"])
        return FigureRun.objects.create(
            revision=revision,
            workflow=workflow,
            workspace=workflow.workspace,
            user=workflow.user,
            image_digest=revision.image_digest,
        )


def reject_revision(revision: FigureRevision, user, reason: str = "") -> FigureRevision:
    ensure_enabled()
    with transaction.atomic():
        revision = FigureRevision.objects.select_for_update().select_related("workflow").get(
            pk=revision.pk
        )
        if revision.workflow.user_id != user.id:
            raise ApprovalError("Only the workflow owner can reject it.")
        if revision.status != FigureRevision.Status.PROPOSED:
            raise ApprovalError("Only a proposed revision can be rejected.")
        revision.status = FigureRevision.Status.REJECTED
        revision.rejected_at = timezone.now()
        revision.rejection_reason = str(reason or "")[:2000]
        revision.save(update_fields=["status", "rejected_at", "rejection_reason"])
        workflow = revision.workflow
        workflow.status = FigureWorkflow.Status.CHANGES_REQUESTED
        workflow.save(update_fields=["status", "updated_at"])
    return revision


def record_review(
    run: FigureRun,
    user,
    verdict: str,
    notes: str = "",
) -> FigureReview:
    """Record a human visual verdict; acceptance publishes the artifacts."""
    ensure_enabled()
    from .publishing import publish_run

    if verdict not in FigureReview.Verdict.values:
        raise ApprovalError("verdict must be accepted or changes_requested.")
    with transaction.atomic():
        run = (
            FigureRun.objects.select_for_update()
            .select_related("workflow", "revision")
            .get(pk=run.pk)
        )
        if run.user_id != user.id:
            raise ApprovalError("Only the workflow owner can review this figure.")
        if run.status != FigureRun.Status.REVIEW_REQUIRED:
            raise ApprovalError("Only a successfully rendered figure can be reviewed.")
        if hasattr(run, "review"):
            raise ApprovalError("This render has already been reviewed.")
        published = []
        if verdict == FigureReview.Verdict.ACCEPTED:
            published = publish_run(run, reviewer=user)
        else:
            run.revision.status = FigureRevision.Status.CHANGES_REQUESTED
            run.revision.save(update_fields=["status"])
        review = FigureReview.objects.create(
            run=run,
            verdict=verdict,
            reviewer=user,
            notes=str(notes or "")[:4000],
            published_paths=published,
        )
        workflow = run.workflow
        if verdict == FigureReview.Verdict.ACCEPTED:
            workflow.status = FigureWorkflow.Status.ACCEPTED
        else:
            workflow.status = FigureWorkflow.Status.CHANGES_REQUESTED
        workflow.save(update_fields=["status", "updated_at"])
    return review
