from django.db.models import Count
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Workspace
from .serializers import (
    WorkspaceCreateSerializer,
    WorkspaceSerializer,
    WorkspaceSettingsSerializer,
    WorkspaceUpdateSerializer,
)
from .services import (
    create_workspace,
    delete_workspace,
    set_default_workspace,
    workspace_for_user,
)


def _annotated(queryset):
    return queryset.annotate(file_count_annotated=Count("files", distinct=True))


class WorkspaceListCreateView(APIView):
    def get(self, request):
        queryset = _annotated(Workspace.objects.filter(owner=request.user))
        return Response(WorkspaceSerializer(queryset, many=True).data)

    def post(self, request):
        serializer = WorkspaceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        workspace = create_workspace(
            request.user,
            serializer.validated_data["name"],
            serializer.validated_data.get("settings"),
            serializer.validated_data.get("is_default", False),
        )
        workspace = _annotated(Workspace.objects.filter(pk=workspace.pk)).get()
        return Response(WorkspaceSerializer(workspace).data, status=status.HTTP_201_CREATED)


class WorkspaceDetailView(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        workspace = _annotated(Workspace.objects.filter(pk=workspace.pk)).get()
        return Response(WorkspaceSerializer(workspace).data)

    def patch(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        serializer = WorkspaceUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if "is_default" in data and data["is_default"]:
            set_default_workspace(request.user, workspace)
        elif "is_default" in data and not data["is_default"]:
            if workspace.is_default:
                workspace.is_default = False
                workspace.save(update_fields=["is_default", "updated_at"])

        if "name" in data:
            workspace.name = data["name"]
            workspace.save(update_fields=["name", "updated_at"])

        workspace = _annotated(Workspace.objects.filter(pk=workspace.pk)).get()
        return Response(WorkspaceSerializer(workspace).data)

    def delete(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        delete_workspace(workspace)
        return Response(status=status.HTTP_204_NO_CONTENT)


class WorkspaceSettingsView(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        return Response(workspace.settings)

    def patch(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        serializer = WorkspaceSettingsSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        workspace.settings = {**workspace.settings, **serializer.validated_data}
        workspace.save(update_fields=["settings", "updated_at"])
        return Response(workspace.settings)
