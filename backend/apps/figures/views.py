import mimetypes
from pathlib import Path

from django.conf import settings
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.workspaces.services import workspace_for_user

from .config import FigureError
from .drafts import ApprovalError, approve_revision, record_review, reject_revision
from .models import FigureRevision, FigureRun, FigureWorkflow
from .serializers import revision_dict, run_dict, workflow_dict


def _workflow(request, workflow_id):
    return get_object_or_404(
        FigureWorkflow.objects.select_related("workspace"),
        pk=workflow_id,
        workspace__owner=request.user,
    )


def _revision(request, revision_id):
    return get_object_or_404(
        FigureRevision.objects.select_related("workflow__workspace"),
        pk=revision_id,
        workflow__workspace__owner=request.user,
    )


def _run(request, run_id):
    return get_object_or_404(
        FigureRun.objects.select_related("workspace"),
        pk=run_id,
        workspace__owner=request.user,
    )


class FigureStatusView(APIView):
    def get(self, request):
        return Response(
            {
                "enabled": bool(settings.DNALINUX_FIGURES_ENABLED),
                "image_configured": bool(
                    settings.DNALINUX_FIGURES_DIGEST.startswith("sha256:")
                ),
                "generated_code_requires_approval": True,
                "generated_code_requires_visual_acceptance": True,
            }
        )


class FigureWorkflowListView(APIView):
    def get(self, request):
        workspace_id = request.query_params.get("workspace_id")
        if not workspace_id:
            return Response(
                {
                    "error": {
                        "code": "workspace_required",
                        "message": "workspace_id is required.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        workspace = workspace_for_user(request.user, workspace_id)
        workflows = (
            FigureWorkflow.objects.filter(workspace=workspace)
            .prefetch_related(
                "inputs", "revisions__run", "draft_files", "runs"
            )
            .order_by("-created_at")
        )
        return Response([workflow_dict(item) for item in workflows])


class FigureWorkflowDetailView(APIView):
    def get(self, request, workflow_id):
        workflow = _workflow(request, workflow_id)
        workflow = (
            FigureWorkflow.objects.prefetch_related(
                "inputs", "revisions__run__review", "draft_files", "runs__review"
            ).get(pk=workflow.pk)
        )
        return Response(workflow_dict(workflow, detail=True))


class ApproveRevisionView(APIView):
    def post(self, request, revision_id):
        revision = _revision(request, revision_id)
        try:
            run = approve_revision(revision, request.user)
        except ApprovalError as exc:
            return Response(
                {"error": {"code": "approval_refused", "message": str(exc)}},
                status=status.HTTP_409_CONFLICT,
            )
        except FigureError as exc:
            return Response(
                {"error": {"code": "figure_unavailable", "message": str(exc)}},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(run_dict(run), status=status.HTTP_201_CREATED)


class RejectRevisionView(APIView):
    def post(self, request, revision_id):
        revision = _revision(request, revision_id)
        try:
            revision = reject_revision(
                revision, request.user, str(request.data.get("reason", ""))
            )
        except ApprovalError as exc:
            return Response(
                {"error": {"code": "rejection_refused", "message": str(exc)}},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(revision_dict(revision, include_files=False))


class ReviewRunView(APIView):
    def post(self, request, run_id):
        run = _run(request, run_id)
        verdict = str(request.data.get("verdict", ""))
        try:
            review = record_review(
                run, request.user, verdict, str(request.data.get("notes", ""))
            )
        except ApprovalError as exc:
            return Response(
                {"error": {"code": "review_refused", "message": str(exc)}},
                status=status.HTTP_409_CONFLICT,
            )
        run = FigureRun.objects.prefetch_related("review").get(pk=run.pk)
        return Response(
            {
                "review": {
                    "verdict": review.verdict,
                    "notes": review.notes,
                    "published_paths": review.published_paths,
                    "created_at": review.created_at,
                },
                "run": run_dict(run),
            }
        )


class RunFileView(APIView):
    def get(self, request, run_id, path):
        run = _run(request, run_id)
        descriptor = next(
            (item for item in (run.artifacts or []) if item.get("path") == path),
            None,
        )
        if descriptor is None:
            return Response(
                {"error": {"code": "not_found", "message": "Artifact not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        source = (
            Path(settings.DNALINUX_FIGURES_STATE_DIR).expanduser()
            / "runs"
            / str(run.id)
            / "imported"
            / path
        )
        if not source.is_file() or source.is_symlink():
            return Response(
                {"error": {"code": "not_found", "message": "Artifact is missing."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        content_type = mimetypes.guess_type(source.name)[0] or "application/octet-stream"
        return FileResponse(
            source.open("rb"),
            content_type=content_type,
            filename=source.name,
        )
