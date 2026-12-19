"""Runtime Service: the single owner of analysis execution.

The service is a separate process. It never holds a DB transaction across a
Podman call; state changes and events are written in short transactions.
"""
import logging
import os
import socket
import time
import uuid
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.events.models import record_event
from apps.files.services import register_file
from apps.runs import adapters
from apps.runs.models import AnalysisRun, RunArtifact, RunStep
from services.paths import resolve_workspace_path, workspace_root
from services.podman import PodmanClient, PodmanError
from services.storage import storage

logger = logging.getLogger(__name__)


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def _event(run, event_type: str, payload: dict) -> None:
    record_event(run.workspace, event_type, {"run_id": str(run.id), **payload})


def _step_event(step: RunStep, event_type: str, payload: dict) -> None:
    _event(step.run, event_type, {"step_id": str(step.id), "step_key": step.step_key, **payload})


class _LogCollector:
    def __init__(self, step_id, workspace_root_path: str = ""):
        self.step_id = str(step_id)
        self.workspace_root_path = workspace_root_path
        self.buffer: list[str] = []
        self.bytes = 0

    def add(self, line: str) -> None:
        if not line:
            return
        if self.workspace_root_path:
            line = line.replace(self.workspace_root_path, "/workspace")
        self.buffer.append(line)
        self.bytes += len(line) + 1
        if self.bytes >= 4096 or len(self.buffer) >= 25:
            self.flush()

    def flush(self) -> None:
        if not self.buffer:
            return
        chunk = "\n".join(self.buffer)
        self.buffer.clear()
        self.bytes = 0
        step = RunStep.objects.select_related("run").get(pk=self.step_id)
        tail = f"{step.log_tail}\n{chunk}" if step.log_tail else chunk
        tail = tail[-settings.DNALINUX_LOG_TAIL_BYTES :]
        RunStep.objects.filter(pk=step.pk).update(log_tail=tail)
        _step_event(step, "run.log", {"chunk": chunk[:16000], "truncated": len(chunk) > 16000})


# --- claiming -------------------------------------------------------------


def claim_step(client: PodmanClient | None = None) -> RunStep | None:
    now = timezone.now()
    with transaction.atomic():
        step = (
            RunStep.objects.select_related("run", "run__workspace", "tool_version")
            .filter(
                status=RunStep.Status.QUEUED,
                run__status__in=[AnalysisRun.Status.QUEUED, AnalysisRun.Status.RUNNING],
                run__cancel_requested=False,
            )
            .order_by("run__created_at", "index")
            .first()
        )
        if step is None:
            return None

        blockers = step.run.steps.filter(index__lt=step.index).exclude(
            status=RunStep.Status.COMPLETED
        )
        if blockers.exists():
            failed = blockers.filter(
                status__in=[
                    RunStep.Status.FAILED,
                    RunStep.Status.CANCELLED,
                    RunStep.Status.INTERRUPTED,
                    RunStep.Status.SKIPPED,
                ]
            ).first()
            if failed is not None:
                _finish_run(
                    step.run,
                    AnalysisRun.Status.FAILED,
                    AnalysisRun.FailureStage.EXECUTION,
                    f"Upstream step {failed.step_key!r} did not complete.",
                )
            return None

        claimed = RunStep.objects.filter(
            pk=step.pk, status=RunStep.Status.QUEUED
        ).update(
            status=RunStep.Status.CLAIMED,
            claimed_by=worker_id(),
            claimed_at=now,
        )
        if claimed != 1:
            return None
        if step.run.status == AnalysisRun.Status.QUEUED:
            step.run.status = AnalysisRun.Status.RUNNING
            step.run.started_at = now
            step.run.save(update_fields=["status", "started_at", "updated_at"])
            _event(step.run, "run.started", {"status": "running"})
        step.refresh_from_db()
    return step


# --- execution ------------------------------------------------------------


def process_step(step_id, client: PodmanClient | None = None) -> None:
    client = client or PodmanClient()
    step = (
        RunStep.objects.select_related("run", "run__workspace", "tool_version")
        .filter(pk=step_id)
        .first()
    )
    if step is None:
        return
    run = step.run
    if run.cancel_requested:
        _cancel_step(step, "Cancelled before execution.")
        return

    host_workspace = workspace_root(run.workspace)
    logs = _LogCollector(step.id, str(host_workspace))
    now = timezone.now()
    step.status = RunStep.Status.PULLING
    step.started_at = now
    step.save(update_fields=["status", "started_at"])
    _step_event(
        step,
        "run.step.started",
        {"index": step.index, "display": step.tool_version.display_name},
    )

    ref = f"{step.tool_version.image_repository}:{step.tool_version.image_tag}"

    try:
        if not client.image_exists(ref):
            client.pull(ref)
        client.verify_architecture(ref)
        resolved_digests = client.resolve_digests(ref)
        pinned = step.tool_version.image_digest
        if pinned:
            if pinned not in resolved_digests:
                raise PodmanError(
                    "Resolved image digest does not match the catalog pin; refusing to run."
                )
            digest = pinned
        else:
            digest = resolved_digests[0]
        step.image_digest = digest
        step.save(update_fields=["image_digest"])

        _check_chained_inputs(step)
        _ensure_output_dirs(step)
        _clear_outputs(step)

        context = adapters.AdapterContext(
            workspace=run.workspace,
            parameters=step.parameters,
            inputs=step.input_paths,
            outputs=step.outputs,
        )
        adapters.prepare(step.tool_version.adapter, context)
        command = adapters.build_command(
            step.tool_version.adapter,
            step.parameters,
            step.input_paths,
            step.outputs,
        )

        name = f"dnalinux-run-{str(step.id)[:8]}-{uuid.uuid4().hex[:6]}"
        resources = step.resources or {}
        container_args = dict(
            name=name,
            image=ref,
            argv=command.argv,
            host_workspace=host_workspace,
            memory_gb=float(resources.get("memory_gb", 2)),
            cpus=float(resources.get("cpu", 1)),
            network=step.network,
            mount_point=command.mount_point,
            mount_subdir=command.mount_subdir,
            env=command.env,
        )
        podman_command = client.build_run_command(**container_args)
        step.status = RunStep.Status.RUNNING
        step.container_name = name
        step.command = list(podman_command)
        step.save(update_fields=["status", "container_name", "command"])
        _step_event(step, "run.step.started", {"status": "running"})

        result = client.run_container(
            **container_args,
            workspace=run.workspace,
            wall_time_seconds=int(resources.get("wall_time_seconds", 3600)),
            stdout_rel=command.stdout_rel,
            on_log=logs.add,
            log_limit=settings.DNALINUX_LOG_TAIL_BYTES,
        )
        logs.flush()
        step.exit_code = result.exit_code
        step.save(update_fields=["exit_code"])

        if result.timed_out:
            _fail_step(
                step,
                AnalysisRun.FailureStage.EXECUTION,
                "Wall-time limit exceeded; container stopped.",
            )
            return
        if run.cancel_requested:
            _cancel_step(step, "Cancelled while running.")
            return
        if result.exit_code != 0:
            _fail_step(
                step,
                AnalysisRun.FailureStage.EXECUTION,
                f"Container exited with code {result.exit_code}.",
            )
            return

        _validate_and_complete(step, client)
    except Exception as exc:  # noqa: BLE001 - persisted with a specific reason
        _fail_step(
            step,
            AnalysisRun.FailureStage.EXECUTION,
            f"{type(exc).__name__}: {str(exc)[:800]}",
        )
    finally:
        logs.flush()
        if step.container_name:
            try:
                client.remove(step.container_name)
            except Exception:  # noqa: BLE001
                logger.warning("Could not remove container %s", step.container_name)


def _ensure_output_dirs(step: RunStep) -> None:
    """Create output parents and let any container UID write into them.

    Some tool images run as root (mapped to a subuid under rootless Podman),
    so the host user's default directory mode is not sufficient.
    """
    try:
        os.chmod(workspace_root(step.run.workspace), 0o777)
    except OSError:
        logger.warning("Could not adjust workspace root permissions")
    for paths in (step.outputs or {}).values():
        for rel in paths:
            try:
                _, host = resolve_workspace_path(
                    step.run.workspace, rel, allow_empty=False
                )
            except Exception:  # noqa: BLE001 - validation will report it
                continue
            host.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(host.parent, 0o777)
            except OSError:
                logger.warning("Could not adjust permissions on %s", host.parent)


def _clear_outputs(step: RunStep) -> None:
    """Remove stale files at declared output paths before a new execution."""
    for paths in (step.outputs or {}).values():
        for rel in paths:
            try:
                _, host = resolve_workspace_path(
                    step.run.workspace, rel, allow_empty=False
                )
            except Exception:  # noqa: BLE001
                continue
            if host.is_file():
                try:
                    host.unlink()
                except OSError:
                    logger.warning("Could not remove stale output %s", host)


def _check_chained_inputs(step: RunStep) -> None:
    for slot, refs in (step.inputs or {}).items():
        for ref in refs:
            if ref.get("kind") != "step_output":
                continue
            producer = step.run.steps.filter(step_key=ref.get("from_step")).first()
            if producer is None or producer.index >= step.index:
                raise PodmanError("Chained input refers to an invalid earlier step.")
            if producer.status != RunStep.Status.COMPLETED:
                raise PodmanError(
                    f"Upstream step {producer.step_key!r} has not completed."
                )
            if not (producer.validation or {}).get("ok"):
                raise PodmanError(
                    f"Upstream step {producer.step_key!r} did not pass output validation."
                )
            for path in ref.get("paths") or []:
                if not storage.exists(step.run.workspace, path):
                    raise PodmanError(
                        f"Upstream output {path!r} is missing; refusing to substitute."
                    )


def _validate_and_complete(step: RunStep, client: PodmanClient) -> None:
    step.status = RunStep.Status.VALIDATING
    step.save(update_fields=["status"])
    _step_event(step, "run.step.validating", {"index": step.index})

    host_workspace = workspace_root(step.run.workspace)
    image = f"{step.tool_version.image_repository}:{step.tool_version.image_tag}"
    mount = adapters.mount_point(step.tool_version.adapter)
    mount_subdir = adapters.mount_subdir(step.tool_version.adapter)
    container_check = None
    if settings.DNALINUX_VALIDATE_IN_CONTAINER:
        def container_check(argv):
            return client.run_check(
                image=image,
                argv=argv,
                host_workspace=host_workspace,
                workspace=step.run.workspace,
                mount_point=mount,
                mount_subdir=mount_subdir,
            )

    try:
        checks = adapters.validate_outputs(
            step.tool_version.adapter,
            step.run.workspace,
            step.outputs,
            container_check=container_check,
            mount_point=mount,
        )
    except Exception as exc:  # noqa: BLE001
        checks = [{"check": "validation", "ok": False, "message": str(exc)[:500]}]

    step.validation = {"ok": adapters.validation_ok(checks), "checks": checks}
    step.save(update_fields=["validation"])

    if not step.validation["ok"]:
        failures = [
            check["message"] or check["check"]
            for check in checks
            if not check["ok"]
        ]
        _fail_step(
            step,
            AnalysisRun.FailureStage.VALIDATION,
            "Output validation failed: " + "; ".join(failures)[:1000],
        )
        return

    artifacts = _register_artifacts(step)
    step.status = RunStep.Status.COMPLETED
    step.completed_at = timezone.now()
    step.save(update_fields=["status", "completed_at"])
    _step_event(
        step,
        "run.step.completed",
        {
            "validation": step.validation,
            "artifacts": [
                {"path": artifact["path"], "file_id": artifact["file_id"]}
                for artifact in artifacts
            ],
        },
    )
    _record_provenance(step, artifacts)
    _advance_run(step.run)


def _register_artifacts(step: RunStep) -> list[dict]:
    artifacts: list[dict] = []
    for group, paths in (step.outputs or {}).items():
        for path in paths:
            file_obj = register_file(step.run.workspace, path)
            artifact, _ = RunArtifact.objects.get_or_create(
                run=step.run,
                step=step,
                path=path,
                defaults={
                    "workspace_file": file_obj,
                    "output_group": group,
                    "size_bytes": file_obj.size_bytes,
                    "format": Path(path).suffix.lstrip(".").lower(),
                    "validation": step.validation,
                },
            )
            payload = {
                "path": path,
                "output_group": group,
                "file_id": str(file_obj.id),
                "size_bytes": file_obj.size_bytes,
            }
            artifacts.append(payload)
            _step_event(step, "artifact.created", payload)
    return artifacts


def _record_provenance(step: RunStep, artifacts: list[dict]) -> None:
    run = step.run
    provenance = dict(run.provenance or {})
    steps = [
        item
        for item in (provenance.get("steps") or [])
        if item.get("step_id") != str(step.id)
    ]
    steps.append(
        {
            "step_id": str(step.id),
            "step_key": step.step_key,
            "index": step.index,
            "tool": step.tool_version.display_name,
            "tool_version_id": str(step.tool_version_id),
            "image_tag": step.image_tag,
            "image_digest": step.image_digest,
            "parameters": step.parameters,
            "inputs": step.inputs,
            "outputs": step.outputs,
            "command": adapters.step_command(step),
            "exit_code": step.exit_code,
            "validation": step.validation,
            "started_at": step.started_at.isoformat() if step.started_at else None,
            "completed_at": step.completed_at.isoformat() if step.completed_at else None,
            "artifacts": artifacts,
        }
    )
    steps.sort(key=lambda item: item["index"])
    provenance["steps"] = steps
    provenance["runtime_worker"] = worker_id()
    provenance["application_version"] = settings.DNALINUX_APP_VERSION
    run.provenance = provenance
    run.save(update_fields=["provenance", "updated_at"])


# --- terminal states ------------------------------------------------------


def _fail_step(step: RunStep, stage: str, error: str) -> None:
    try:
        error = error.replace(str(workspace_root(step.run.workspace)), "/workspace")
    except Exception:  # noqa: BLE001
        pass
    step.status = RunStep.Status.FAILED
    step.failure_stage = stage
    step.error = error
    step.completed_at = timezone.now()
    step.save(update_fields=["status", "failure_stage", "error", "completed_at"])
    _step_event(step, "run.step.failed", {"stage": stage, "error": error})
    _finish_run(step.run, AnalysisRun.Status.FAILED, stage, error)


def _cancel_step(step: RunStep, error: str) -> None:
    step.status = RunStep.Status.CANCELLED
    step.failure_stage = AnalysisRun.FailureStage.CANCELLED
    step.error = error
    step.completed_at = timezone.now()
    step.save(update_fields=["status", "failure_stage", "error", "completed_at"])
    _step_event(step, "run.step.cancelled", {"error": error})
    _finish_run(
        step.run,
        AnalysisRun.Status.CANCELLED,
        AnalysisRun.FailureStage.CANCELLED,
        error,
    )


def _finish_run(run: AnalysisRun, status: str, stage: str, error: str) -> None:
    run.refresh_from_db()
    if run.status in {
        AnalysisRun.Status.COMPLETED,
        AnalysisRun.Status.COMPLETED_WITH_WARNINGS,
        AnalysisRun.Status.FAILED,
        AnalysisRun.Status.CANCELLED,
        AnalysisRun.Status.INTERRUPTED,
    }:
        return
    run.status = status
    run.failure_stage = stage
    run.error = error
    run.completed_at = timezone.now()
    run.save(
        update_fields=["status", "failure_stage", "error", "completed_at", "updated_at"]
    )
    run.steps.filter(status__in=[RunStep.Status.QUEUED, RunStep.Status.CLAIMED]).update(
        status=RunStep.Status.SKIPPED
    )
    event_type = {
        AnalysisRun.Status.FAILED: "run.failed",
        AnalysisRun.Status.CANCELLED: "run.cancelled",
        AnalysisRun.Status.INTERRUPTED: "run.interrupted",
    }.get(status, "run.failed")
    _event(
        run,
        event_type,
        {"status": status, "stage": stage, "error": error},
    )


def _advance_run(run: AnalysisRun) -> None:
    run.refresh_from_db()
    if run.status in {
        AnalysisRun.Status.FAILED,
        AnalysisRun.Status.CANCELLED,
        AnalysisRun.Status.INTERRUPTED,
        AnalysisRun.Status.COMPLETED,
        AnalysisRun.Status.COMPLETED_WITH_WARNINGS,
    }:
        return
    if run.cancel_requested:
        _finish_run(
            run,
            AnalysisRun.Status.CANCELLED,
            AnalysisRun.FailureStage.CANCELLED,
            "Cancelled by the user.",
        )
        return
    steps = list(run.steps.all())
    if any(
        step.status in {
            RunStep.Status.FAILED,
            RunStep.Status.CANCELLED,
            RunStep.Status.INTERRUPTED,
            RunStep.Status.SKIPPED,
        }
        for step in steps
    ):
        _finish_run(
            run,
            AnalysisRun.Status.FAILED,
            AnalysisRun.FailureStage.EXECUTION,
            "An upstream step did not complete.",
        )
        return
    if steps and all(step.status == RunStep.Status.COMPLETED for step in steps):
        run.status = AnalysisRun.Status.COMPLETED
        run.completed_at = timezone.now()
        run.save(update_fields=["status", "completed_at", "updated_at"])
        _event(run, "run.completed", {"status": "completed"})
        return
    if run.status != AnalysisRun.Status.RUNNING:
        run.status = AnalysisRun.Status.RUNNING
        run.save(update_fields=["status", "updated_at"])


# --- cancellation and reconciliation --------------------------------------


def request_cancel(run: AnalysisRun, client: PodmanClient | None = None) -> None:
    client = client or PodmanClient()
    run.cancel_requested = True
    run.save(update_fields=["cancel_requested", "updated_at"])
    active = run.steps.filter(
        status__in=[
            RunStep.Status.CLAIMED,
            RunStep.Status.PULLING,
            RunStep.Status.RUNNING,
            RunStep.Status.VALIDATING,
        ]
    )
    for step in active:
        if step.container_name:
            try:
                client.stop(step.container_name)
            except Exception:  # noqa: BLE001
                logger.warning("Could not stop container %s", step.container_name)
    if not active.exists():
        _finish_run(
            run,
            AnalysisRun.Status.CANCELLED,
            AnalysisRun.FailureStage.CANCELLED,
            "Cancelled by the user.",
        )


def reconcile_runs(client: PodmanClient | None = None) -> int:
    """Recover runs left active by a previous Runtime Service process.

    Live containers are left running (the plan's rule); exited containers are
    validated and finalized; missing containers become ``interrupted``. Nothing
    is ever rerun automatically.
    """
    client = client or PodmanClient()
    recovered = 0
    active_runs = AnalysisRun.objects.filter(
        status__in=[AnalysisRun.Status.RUNNING, AnalysisRun.Status.VALIDATING]
    )
    for run in active_runs:
        active_steps = run.steps.filter(
            status__in=[
                RunStep.Status.CLAIMED,
                RunStep.Status.PULLING,
                RunStep.Status.RUNNING,
                RunStep.Status.VALIDATING,
            ]
        )
        for step in active_steps:
            if not step.container_name:
                step.status = RunStep.Status.INTERRUPTED
                step.error = "Runtime restarted before the container started."
                step.save(update_fields=["status", "error"])
                _finish_run(
                    run,
                    AnalysisRun.Status.INTERRUPTED,
                    AnalysisRun.FailureStage.INTERRUPTED,
                    "Runtime restarted before the container started.",
                )
                recovered += 1
                break
            info = client.inspect_container(step.container_name)
            if info is None:
                step.status = RunStep.Status.INTERRUPTED
                step.error = "Container is gone; outcome unknown."
                step.save(update_fields=["status", "error"])
                _finish_run(
                    run,
                    AnalysisRun.Status.INTERRUPTED,
                    AnalysisRun.FailureStage.INTERRUPTED,
                    "Container is gone; outcome unknown.",
                )
                recovered += 1
                break
            state = info.get("State") or {}
            if state.get("Running"):
                logger.warning(
                    "Run %s step %s container is still running; leaving it alone.",
                    run.id,
                    step.step_key,
                )
                continue
            step.exit_code = state.get("ExitCode", 1)
            step.save(update_fields=["exit_code"])
            if step.exit_code != 0:
                _fail_step(
                    step,
                    AnalysisRun.FailureStage.EXECUTION,
                    f"Container exited with code {step.exit_code} after a restart.",
                )
            else:
                _validate_and_complete(step, client)
            recovered += 1
    return recovered


def adopt_active_containers(client: PodmanClient | None = None) -> int:
    """Finalize containers that were left running by a previous runtime process.

    Called periodically by the Runtime Service. This is what lets a restarted
    service adopt live work without rerunning it: running containers are left
    alone; exited containers are validated/finalized; missing ones are
    interrupted.
    """
    client = client or PodmanClient()
    adopted = 0
    steps = (
        RunStep.objects.select_related("run", "run__workspace", "tool_version")
        .filter(
            status__in=[
                RunStep.Status.CLAIMED,
                RunStep.Status.PULLING,
                RunStep.Status.RUNNING,
                RunStep.Status.VALIDATING,
            ]
        )
        .exclude(container_name="")
    )
    for step in steps:
        if step.run.status in {
            AnalysisRun.Status.COMPLETED,
            AnalysisRun.Status.COMPLETED_WITH_WARNINGS,
            AnalysisRun.Status.FAILED,
            AnalysisRun.Status.CANCELLED,
            AnalysisRun.Status.INTERRUPTED,
        }:
            continue
        info = client.inspect_container(step.container_name)
        if info is None:
            step.status = RunStep.Status.INTERRUPTED
            step.error = "Container is gone; outcome unknown."
            step.save(update_fields=["status", "error"])
            _finish_run(
                step.run,
                AnalysisRun.Status.INTERRUPTED,
                AnalysisRun.FailureStage.INTERRUPTED,
                step.error,
            )
            adopted += 1
            continue
        state = info.get("State") or {}
        if state.get("Running"):
            continue
        step.exit_code = state.get("ExitCode", 1)
        step.save(update_fields=["exit_code"])
        if step.run.cancel_requested:
            _cancel_step(step, "Cancelled while running.")
        elif step.exit_code != 0:
            _fail_step(
                step,
                AnalysisRun.FailureStage.EXECUTION,
                f"Container exited with code {step.exit_code}.",
            )
        else:
            _validate_and_complete(step, client)
        adopted += 1
    return adopted


def run_pending(*, client: PodmanClient | None = None, max_steps: int | None = None) -> int:
    client = client or PodmanClient()
    processed = 0
    while max_steps is None or processed < max_steps:
        step = claim_step(client)
        if step is None:
            break
        process_step(step.id, client)
        processed += 1
    return processed
