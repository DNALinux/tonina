from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.workspaces.services import workspace_for_user
from services.paths import workspace_root
from services.podman import PodmanClient, PodmanError

from .models import ToolDefinition, ToolVersion
from .serializers import ToolDefinitionSerializer, ToolVersionSerializer


class ToolListView(APIView):
    def get(self, request):
        tools = ToolDefinition.objects.prefetch_related("versions").all()
        return Response(ToolDefinitionSerializer(tools, many=True).data)


class ToolVersionDetailView(APIView):
    def get(self, request, version_id):
        version = ToolVersion.objects.select_related("tool").filter(pk=version_id).first()
        if version is None:
            return Response(
                {"error": {"code": "not_found", "message": "Tool version not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(ToolVersionSerializer(version).data)


class ToolValidateView(APIView):
    """Run the catalog smoke command. Opt-in, from Settings; never automatic."""

    def post(self, request, version_id):
        version = ToolVersion.objects.select_related("tool").filter(pk=version_id).first()
        if version is None:
            return Response(
                {"error": {"code": "not_found", "message": "Tool version not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        if version.support_status != ToolVersion.SupportStatus.AVAILABLE:
            return Response(
                {
                    "error": {
                        "code": "not_available",
                        "message": "This tool version is not integrated.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not version.smoke_command:
            return Response(
                {
                    "error": {
                        "code": "no_smoke_test",
                        "message": "No smoke command is defined for this version.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        workspace_id = request.data.get("workspace_id")
        if not workspace_id:
            return Response(
                {
                    "error": {
                        "code": "workspace_required",
                        "message": "workspace_id is required to mount a workspace.",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        workspace = workspace_for_user(request.user, workspace_id)
        client = PodmanClient()
        ref = version.pinned_ref
        try:
            if not client.image_exists(ref):
                client.pull(ref)
            client.verify_architecture(ref)
            exit_code, output = client.run_check(
                image=ref,
                argv=list(version.smoke_command),
                host_workspace=workspace_root(workspace),
                workspace=workspace,
            )
        except PodmanError as exc:
            return Response(
                {
                    "ok": False,
                    "error": {"code": "podman_error", "message": str(exc)[:1000]},
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(
            {"ok": exit_code == 0, "exit_code": exit_code, "output": output[-4000:]}
        )
