"""Worker for submitted authored-figure revisions.

This queue is deliberately separate from the catalog Runtime Service. A run
never gets a workspace mount: inputs are copied into a sealed read-only tree,
code runs in the isolated sandbox, and only allowlisted output files are
imported and then published to the workspace automatically.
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
from apps.figures.publishing import publish_run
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
            raise WorkerError("A submitted input is no longer available.") from exc
        if rel != item.get("path") or not host.is_file():
            raise WorkerError("A submitted input moved after submission.")
        sha, size = hash_file(
            host, max_bytes=settings.DNALINUX_FIGURES_MAX_INPUT_BYTES
        )
        if sha != item.get("sha256") or size != item.get("size_bytes"):
            raise WorkerError("A submitted input changed after submission.")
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
        raise WorkerError("Unsupported entrypoint.")
    return [interpreter, f"/ftmp/draft/{revision.entrypoint}"]


def _authorization_sources(run: FigureRun) -> list[str]:
    revision = run.revision
    helper = (
        "/opt/biofigure/scripts/figure_style.R"
        if revision.entrypoint.endswith(".R")
        else "/opt/biofigure/scripts/figure_style.py"
    )
    sources = [f"/ftmp/draft/{revision.entrypoint}", helper]
    for item in revision.inputs:
        sources.append(f"/ftmp/input/{item['path']}")
    return sources


def _stage_ghostscript(
    run: FigureRun,
    paths: sandbox.SandboxPaths,
    image: str,
    logs: list[str],
) -> None:
    """Copy Ghostscript inside the sandbox so container-host LSM profiles do not
    block PDF finalization on the writable /ftmp volume."""
    if not run.revision.entrypoint.endswith(".R"):
        return
    result = sandbox.run_isolated(
        paths,
        image=image,
        argv=["sh", "-c", "cp /usr/bin/gs /ftmp/gs && chmod 755 /ftmp/gs"],
        timeout_seconds=60,
        memory_gb=1.0,
        cpus=1.0,
        mount_draft=False,
        mount_input=False,
        on_log=logs.append,
    )
    if result.exit_code != 0 or result.timed_out or result.output_limit_exceeded:
        raise WorkerError(
            "Could not stage Ghostscript in the render sandbox: "
            + (result.log[-2000:] or "no output")
        )


def _issue_authorization(
    run: FigureRun, paths: sandbox.SandboxPaths, image: str, logs: list[str]
) -> None:
    """Issue BioFigure's single-use authorization bound to the sealed inputs."""
    receipt = (
        "/ftmp/preparation-bound.json"
        if (paths.work / "preparation-bound.json").is_file()
        else "/ftmp/results/preparation.json"
    )
    argv = [
        "python3",
        "/opt/biofigure/scripts/authorize_render.py",
        "--receipt",
        receipt,
        "--design-spec",
        "/ftmp/draft/design-spec.yaml",
        "--output",
        "/ftmp/authorization.json",
    ]
    for source in _authorization_sources(run):
        argv.extend(["--source", source])
    limits = run.revision.limits
    result = sandbox.run_isolated(
        paths,
        image=image,
        argv=argv,
        timeout_seconds=min(120, int(limits.get("wall_time_seconds", 1800))),
        memory_gb=min(2.0, float(limits.get("memory_gb", 6))),
        cpus=1.0,
        on_log=logs.append,
    )
    if result.timed_out:
        raise WorkerError("BioFigure render authorization timed out.")
    if result.output_limit_exceeded:
        raise WorkerError("BioFigure render authorization exceeded the output quota.")
    if result.exit_code != 0:
        raise WorkerError(
            "BioFigure render authorization failed: "
            + (result.log[-4000:] or "no output")
        )


def execute_run(run: FigureRun, *, client=None) -> FigureRun:
    """Execute one claimed run, publish its artifacts, and record the outcome."""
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
                "Trusted BioFigure preparation/Design Spec checks failed."
            )

        _stage_ghostscript(run, paths, image, logs)
        _issue_authorization(run, paths, image, logs)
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
        run.save(update_fields=["artifacts", "updated_at"])
        published = publish_run(run)
        completed = timezone.now()
        run.published_paths = published
        run.published_at = completed
        run.status = FigureRun.Status.COMPLETED
        run.completed_at = completed
        run.save(
            update_fields=[
                "published_paths",
                "published_at",
                "status",
                "completed_at",
                "updated_at",
            ]
        )
        FigureWorkflow.objects.filter(pk=run.workflow_id).update(
            status=FigureWorkflow.Status.COMPLETED
        )
    except Exception as exc:  # noqa: BLE001 - persisted for the user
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
        # ``root/imported`` remain available for artifact endpoints.
        for name in ("work", "sealed"):
            sandbox.remove_tree(root / name)
    return run


def process_next_run(*, client=None) -> bool:
    run = claim_next_run(client=client)
    if run is None:
        return False
    execute_run(run, client=client)
    return True
