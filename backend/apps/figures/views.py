import mimetypes
from pathlib import Path

from django.conf import settings
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.workspaces.services import workspace_for_user

from .models import FigureRun, FigureWorkflow
from .serializers import run_dict, workflow_dict


def _workflow(request, workflow_id):
    return get_object_or_404(
        FigureWorkflow.objects.select_related("workspace"),
        pk=workflow_id,
        workspace__owner=request.user,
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
                "inputs", "revisions__run", "draft_files", "runs"
            ).get(pk=workflow.pk)
        )
        return Response(workflow_dict(workflow, detail=True))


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
