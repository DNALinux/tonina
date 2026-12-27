"""Worker for explicitly approved authored-figure revisions.

This queue is deliberately separate from the catalog Runtime Service. A run
never gets a workspace mount: inputs are copied into a sealed read-only tree,
code runs in the isolated sandbox, and only allowlisted output files are
imported for human review.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.files.models import WorkspaceFile
from apps.figures import biofigure, sandbox
from apps.figures.config import runtime_config
from apps.figures.drafts import _verify_revision_inputs, hash_file
from apps.figures.models import FigureRun, FigureWorkflow
from services.errors import InvalidPath, PathNotFound
from services.paths import resolve_workspace_path
from services.podman import PodmanClient


class WorkerError(Exception):
    pass


def _state_root() -> Path:
    root = Path(settings.DNALINUX_FIGURES_STATE_DIR).expanduser()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def claim_next_run(client=None) -> FigureRun | None:
    with transaction.atomic():
        run = (
            FigureRun.objects.select_for_update()
            .filter(status=FigureRun.Status.QUEUED)
            .order_by("created_at")
            .first()
        )
        if run is None:
            return None
        run.status = FigureRun.Status.RUNNING
        run.started_at = timezone.now()
        run.save(update_fields=["status", "started_at", "updated_at"])
        FigureWorkflow.objects.filter(pk=run.workflow_id).update(
            status=FigureWorkflow.Status.RUNNING
        )
    return run


def _stage_revision(run: FigureRun, paths: sandbox.SandboxPaths) -> None:
    revision = run.revision
    for item in revision.files:
        target = paths.sealed_draft / item["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item["content"], encoding="utf-8")
    sandbox.seal_tree(paths.sealed_draft)

    for item in revision.inputs:
        try:
            file_obj = WorkspaceFile.objects.get(
                pk=item["file_id"], workspace=run.workspace
            )
            rel, host = resolve_workspace_path(
                run.workspace, file_obj.path, must_exist=True
            )
        except (WorkspaceFile.DoesNotExist, InvalidPath, PathNotFound, KeyError) as exc:
            raise WorkerError("An approved input is no longer available.") from exc
        if rel != item.get("path") or not host.is_file():
            raise WorkerError("An approved input moved after approval.")
        sha, size = hash_file(
            host, max_bytes=settings.DNALINUX_FIGURES_MAX_INPUT_BYTES
        )
        if sha != item.get("sha256") or size != item.get("size_bytes"):
            raise WorkerError("An approved input changed after approval.")
        target = paths.sealed_input / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(host, target)
    sandbox.seal_tree(paths.sealed_input)


def _entrypoint_argv(run: FigureRun) -> list[str]:
    revision = run.revision
    if revision.entrypoint == "render.R":
        interpreter = "Rscript"
    elif revision.entrypoint == "render.py":
        interpreter = "/opt/biofigure-venv/bin/python"
    else:
        raise WorkerError("Unsupported approved entrypoint.")
    return [interpreter, f"/ftmp/draft/{revision.entrypoint}"]


def execute_run(run: FigureRun, *, client=None) -> FigureRun:
    """Execute one claimed run. Human visual acceptance is still required."""
    runtime_config()
    client = client or PodmanClient()
    run = FigureRun.objects.select_related(
        "workflow", "revision", "workspace", "user"
    ).get(pk=run.pk)
    logs = []
    root = _state_root() / "runs" / str(run.id)
    paths = sandbox.make_paths(root)
    try:
        _verify_revision_inputs(run.revision)
        _stage_revision(run, paths)
        image, digest = sandbox.ensure_pinned_image(client)
        run.image_digest = digest
        run.save(update_fields=["image_digest"])

        validation = run.revision.validation
        stored_receipt = (
            validation.get("preparation_receipt")
            if isinstance(validation, dict)
            else None
        )
        preflight = biofigure.preflight_files(
            paths, preparation_receipt=stored_receipt
        )
        run.trusted_preflight = preflight
        run.save(update_fields=["trusted_preflight", "updated_at"])
        if not preflight.get("ok"):
            raise WorkerError(
                "Trusted BioFigure preparation/Design Spec checks failed after approval."
            )

        name_argv = _entrypoint_argv(run)
        result = sandbox.run_isolated(
            paths,
            image=image,
            argv=name_argv,
            timeout_seconds=int(run.revision.limits.get("wall_time_seconds", 1800)),
            memory_gb=float(run.revision.limits.get("memory_gb", 6)),
            cpus=float(run.revision.limits.get("cpus", 2)),
            on_log=logs.append,
        )
        run.exit_code = result.exit_code
        run.logs = "\n".join(line for line in logs if line)[
            -settings.DNALINUX_LOG_TAIL_BYTES :
        ]
        run.save(update_fields=["exit_code", "logs", "updated_at"])

        if result.timed_out:
            raise WorkerError("Figure code exceeded the wall-time limit.")
        if result.output_limit_exceeded:
            raise WorkerError("Figure code exceeded the output quota.")
        if result.exit_code != 0:
            raise WorkerError(f"Figure code exited with status {result.exit_code}.")

        artifacts = sandbox.import_artifacts(paths)
        figures = [item for item in artifacts if item["format"] in {"png", "pdf"}]
        if not figures:
            raise WorkerError("The run produced no valid PNG or PDF figure.")
        run.artifacts = artifacts
        run.status = FigureRun.Status.REVIEW_REQUIRED
        run.completed_at = timezone.now()
        run.save(update_fields=["artifacts", "status", "completed_at", "updated_at"])
        FigureWorkflow.objects.filter(pk=run.workflow_id).update(
            status=FigureWorkflow.Status.REVIEW_REQUIRED
        )
    except Exception as exc:  # noqa: BLE001 - persisted for the reviewer
        run.status = FigureRun.Status.FAILED
        run.error = f"{type(exc).__name__}: {str(exc)[:2000]}"
        run.completed_at = timezone.now()
        run.logs = ("\n".join(line for line in logs if line) or run.logs)[
            -settings.DNALINUX_LOG_TAIL_BYTES :
        ]
        run.save(
            update_fields=["status", "error", "logs", "completed_at", "updated_at"]
        )
        FigureWorkflow.objects.filter(pk=run.workflow_id).update(
            status=FigureWorkflow.Status.FAILED
        )
    finally:
        # The source and output staging trees are disposable; imported files in
        # ``root/imported`` remain available for review.
        for name in ("work", "sealed"):
            sandbox.remove_tree(root / name)
    return run


def process_next_run(*, client=None) -> bool:
    run = claim_next_run(client=client)
    if run is None:
        return False
    execute_run(run, client=client)
    return True
