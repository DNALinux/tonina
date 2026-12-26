from urllib.parse import quote

from django.conf import settings


def _review_dict(review):
    if review is None:
        return None
    return {
        "id": str(review.id),
        "verdict": review.verdict,
        "reviewer_id": str(review.reviewer_id or ""),
        "notes": review.notes,
        "published_paths": review.published_paths,
        "created_at": review.created_at,
    }


def run_dict(run):
    review = None
    try:
        review = run.review
    except Exception:
        review = None
    return {
        "id": str(run.id),
        "revision_id": str(run.revision_id),
        "status": run.status,
        "image_digest": run.image_digest,
        "exit_code": run.exit_code,
        "logs": run.logs,
        "error": run.error,
        "artifacts": [
            {
                **item,
                "file_url": (
                    f"/api/v1/figures/runs/{run.id}/files/"
                    f"{quote(item['path'], safe='/')}"
                ),
            }
            for item in (run.artifacts or [])
        ],
        "trusted_preflight": run.trusted_preflight,
        "started_at": run.started_at,
        "completed_at": run.completed_at,
        "created_at": run.created_at,
        "review": _review_dict(review),
    }


def revision_dict(revision, *, include_files=True):
    run = None
    try:
        run = revision.run
    except Exception:
        run = None
    data = {
        "id": str(revision.id),
        "number": revision.number,
        "status": revision.status,
        "entrypoint": revision.entrypoint,
        "interpreter": revision.interpreter,
        "validation": revision.validation,
        "image": f"{revision.image_repository}@{revision.image_digest}",
        "limits": revision.limits,
        "inputs": revision.inputs,
        "created_at": revision.created_at,
        "approved_at": revision.approved_at,
        "rejected_at": revision.rejected_at,
        "rejection_reason": revision.rejection_reason,
        "run": run_dict(run) if run else None,
    }
    if include_files:
        data["files"] = revision.files
    return data


def workflow_dict(workflow, *, detail=False):
    revisions = list(workflow.revisions.all().order_by("-number"))
    runs = list(workflow.runs.all().order_by("-created_at"))
    inputs = [
        {
            "file_id": str(item.file_id),
            "path": item.path,
            "role": item.role,
            "size_bytes": item.size_bytes,
            "container_path": f"/ftmp/input/{item.path}",
        }
        for item in workflow.inputs.all()
    ]
    data = {
        "id": str(workflow.id),
        "workspace_id": str(workflow.workspace_id),
        "goal": workflow.goal,
        "status": workflow.status,
        "last_validation": workflow.last_validation,
        "last_validated_at": workflow.last_validated_at,
        "created_at": workflow.created_at,
        "updated_at": workflow.updated_at,
        "inputs": inputs,
        "revisions": [
            revision_dict(item, include_files=detail) for item in revisions
        ],
        "runs": [run_dict(item) for item in runs] if detail else [],
    }
    if detail:
        data["draft_files"] = [
            {
                "path": item.path,
                "content": item.content,
                "sha256": item.sha256,
                "size_bytes": item.size_bytes,
                "updated_at": item.updated_at,
            }
            for item in workflow.draft_files.all()
        ]
        data["enabled"] = bool(settings.DNALINUX_FIGURES_ENABLED)
    return data
