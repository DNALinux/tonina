"""Publish only after a human records visual acceptance."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from apps.files.services import register_file
from services.paths import normalize_relative_path, resolve_workspace_path

from .config import FigureError
from .drafts import hash_file
from .models import FigureRun


class PublishError(FigureError):
    pass


def _state_root() -> Path:
    root = Path(settings.DNALINUX_FIGURES_STATE_DIR).expanduser()
    return root


def publish_run(run: FigureRun, *, reviewer=None) -> list[str]:
    """Copy accepted, imported artifacts and provenance into the workspace."""
    run = FigureRun.objects.select_related(
        "workflow", "revision", "workspace", "user"
    ).get(pk=run.pk)
    source_root = _state_root() / "runs" / str(run.id) / "imported"
    short = str(run.workflow_id).split("-")[0][:8]
    target_dir = f"results/biofigure/{short}-r{run.revision.number}-{str(run.id)[:6]}"
    try:
        target_dir = normalize_relative_path(target_dir, allow_empty=False)
    except Exception as exc:  # noqa: BLE001
        raise PublishError("Could not construct a safe publication path.") from exc

    written: list[str] = []
    workspace = run.workspace

    def copy_file(rel_source: Path, rel_target: str, expected_sha: str | None = None) -> None:
        if rel_source.is_symlink() or not rel_source.is_file():
            raise PublishError("An imported artifact is missing or not a regular file.")
        rel, target = resolve_workspace_path(
            workspace, rel_target, allow_empty=False, must_exist=False
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        # Ensure the resolved destination is still below the workspace root by
        # resolving after the parent exists.
        _, target = resolve_workspace_path(
            workspace, rel, allow_empty=False, must_exist=False
        )
        if expected_sha:
            sha, _ = hash_file(rel_source)
            if sha != expected_sha:
                raise PublishError("An imported artifact changed before publication.")
        shutil.copyfile(rel_source, target)
        size = target.stat().st_size
        register_file(workspace, rel, size_bytes=size)
        written.append(rel)

    try:
        for item in run.artifacts:
            rel = normalize_relative_path(item["path"], allow_empty=False)
            source = source_root / rel
            copy_file(source, f"{target_dir}/rendered/{rel}", item.get("sha256"))

        for item in run.revision.files:
            rel = normalize_relative_path(item["path"], allow_empty=False)
            target_rel = f"{target_dir}/source/{rel}"
            _, target = resolve_workspace_path(
                workspace, target_rel, allow_empty=False, must_exist=False
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(item["content"], encoding="utf-8")
            register_file(workspace, target_rel, size_bytes=target.stat().st_size)
            written.append(target_rel)

        provenance = {
            "workflow_id": str(run.workflow_id),
            "goal": run.workflow.goal,
            "revision": run.revision.number,
            "revision_files": [
                {"path": item["path"], "sha256": item["sha256"]}
                for item in run.revision.files
            ],
            "inputs": [
                {
                    "path": item["path"],
                    "sha256": item["sha256"],
                    "role": item.get("role", ""),
                }
                for item in run.revision.inputs
            ],
            "approved_by": str(run.revision.approved_by_id or ""),
            "approved_at": run.revision.approved_at.isoformat()
            if run.revision.approved_at
            else None,
            "reviewed_by": str(reviewer.id) if reviewer is not None else "",
            "accepted_at": timezone.now().isoformat(),
            "image": f"{run.revision.image_repository}@{run.revision.image_digest}",
            "trusted_preflight": run.trusted_preflight,
            "code_receipts": "untrusted diagnostics produced by approved generated code",
            "artifacts": run.artifacts,
            "note": (
                "Approved generated code ran in an isolated sandbox. Visual "
                "acceptance was recorded by the named reviewer; the system does "
                "not independently establish scientific correctness."
            ),
        }
        provenance_rel = f"{target_dir}/provenance.json"
        _, target = resolve_workspace_path(
            workspace, provenance_rel, allow_empty=False, must_exist=False
        )
        target.write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
        register_file(workspace, provenance_rel, size_bytes=target.stat().st_size)
        written.append(provenance_rel)
    except Exception:
        for rel in written:
            try:
                _, path = resolve_workspace_path(workspace, rel, allow_empty=False)
                if path.is_file():
                    path.unlink()
            except Exception:
                pass
        raise
    return written
