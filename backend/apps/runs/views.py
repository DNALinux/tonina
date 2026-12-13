from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.workspaces.services import workspace_for_user
from services.podman import PodmanClient

from .models import AnalysisPlan, AnalysisRun, RunArtifact, RunStep
from .plan_builder import PlanValidationError, approve_plan, create_plan
from .serializers import (
    PlanSerializer,
    RunArtifactSerializer,
    RunSerializer,
    RunStepSerializer,
)
from .runtime_service_utils import cancel_run


def _workspace(request):
    workspace_id = request.query_params.get("workspace_id") or request.data.get(
        "workspace_id"
    )
    if not workspace_id:
        return None
    return workspace_for_user(request.user, workspace_id)


def _plan(request, plan_id) -> AnalysisPlan:
    return get_object_or_404(AnalysisPlan, pk=plan_id, workspace__owner=request.user)


def _run(request, run_id) -> AnalysisRun:
    return get_object_or_404(AnalysisRun, pk=run_id, workspace__owner=request.user)


class PlanListCreateView(APIView):
    def get(self, request):
        workspace = _workspace(request)
        if workspace is None:
            return Response(
                {"error": {"code": "workspace_required", "message": "workspace_id is required."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        plans = AnalysisPlan.objects.filter(workspace=workspace)
        conversation_id = request.query_params.get("conversation_id")
        if conversation_id:
            plans = plans.filter(conversation_id=conversation_id)
        return Response(PlanSerializer(plans, many=True).data)

    def post(self, request):
        workspace_id = request.data.get("workspace_id")
        if not workspace_id:
            return Response(
                {"error": {"code": "workspace_required", "message": "workspace_id is required."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        workspace = workspace_for_user(request.user, workspace_id)
        payload = request.data.get("plan")
        if payload is None:
            payload = {key: value for key, value in request.data.items() if key != "workspace_id"}
        conversation = None
        conversation_id = request.data.get("conversation_id")
        if conversation_id:
            from apps.chat.models import Conversation

            conversation = get_object_or_404(
                Conversation, pk=conversation_id, workspace=workspace
            )
        try:
            plan = create_plan(workspace, request.user, payload, conversation=conversation)
        except PlanValidationError as exc:
            return Response(
                {
                    "error": {
                        "code": "plan_invalid",
                        "message": "The plan was rejected by server-side validation.",
                        "errors": exc.errors,
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(PlanSerializer(plan).data, status=status.HTTP_201_CREATED)


class PlanDetailView(APIView):
    def get(self, request, plan_id):
        return Response(PlanSerializer(_plan(request, plan_id)).data)


class ApprovePlanView(APIView):
    def post(self, request, plan_id):
        plan = _plan(request, plan_id)
        try:
            run = approve_plan(plan, request.user)
        except PlanValidationError as exc:
            return Response(
                {
                    "error": {
                        "code": "plan_invalidated",
                        "message": "The plan can no longer be approved; re-propose with current files.",
                        "errors": exc.errors,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )
        return Response(RunSerializer(run).data, status=status.HTTP_201_CREATED)


class RejectPlanView(APIView):
    def post(self, request, plan_id):
        plan = _plan(request, plan_id)
        if plan.status != AnalysisPlan.Status.PROPOSED:
            return Response(
                {"error": {"code": "not_proposed", "message": "Only proposed plans can be rejected."}},
                status=status.HTTP_409_CONFLICT,
            )
        from django.utils import timezone

        plan.status = AnalysisPlan.Status.REJECTED
        plan.rejection_reason = str(request.data.get("reason", ""))[:2000]
        plan.rejected_at = timezone.now()
        plan.save(update_fields=["status", "rejection_reason", "rejected_at", "updated_at"])
        return Response(PlanSerializer(plan).data)


class RunListView(APIView):
    def get(self, request):
        workspace = _workspace(request)
        if workspace is None:
            return Response(
                {"error": {"code": "workspace_required", "message": "workspace_id is required."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        runs = AnalysisRun.objects.filter(workspace=workspace).prefetch_related("steps")
        return Response(RunSerializer(runs, many=True).data)


class RunDetailView(APIView):
    def get(self, request, run_id):
        run = get_object_or_404(
            AnalysisRun.objects.prefetch_related("steps"),
            pk=run_id,
            workspace__owner=request.user,
        )
        return Response(RunSerializer(run).data)


class RunLogsView(APIView):
    def get(self, request, run_id):
        run = _run(request, run_id)
        step_id = request.query_params.get("step_id")
        steps = run.steps.all()
        if step_id:
            steps = steps.filter(pk=step_id)
        return Response(
            {
                "run_id": str(run.id),
                "logs": [
                    {
                        "step_id": str(step.id),
                        "step_key": step.step_key,
                        "status": step.status,
                        "log_tail": step.log_tail,
                    }
                    for step in steps
                ],
            }
        )


class RunArtifactsView(APIView):
    def get(self, request, run_id):
        run = _run(request, run_id)
        artifacts = RunArtifact.objects.filter(run=run).select_related("workspace_file")
        return Response(RunArtifactSerializer(artifacts, many=True).data)


class CancelRunView(APIView):
    def post(self, request, run_id):
        run = _run(request, run_id)
        cancel_run(run, PodmanClient())
        run.refresh_from_db()
        return Response(RunSerializer(run).data, status=status.HTTP_202_ACCEPTED)
