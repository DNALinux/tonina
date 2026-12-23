import os

from django.http import FileResponse, StreamingHttpResponse
from django.utils.http import content_disposition_header
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.workspaces.services import workspace_for_user
from services import paths as path_services
from services.errors import StorageUnavailable, UnsupportedPreview
from services.paths import canonical_path, display_name, resolve_workspace_path

from .archives import stream_directory_zip
from .serializers import (
    DirectoryEntrySerializer,
    PathSerializer,
    RenameFileSerializer,
    WorkspaceFileSerializer,
)
from .services import (
    create_directory,
    delete_directory,
    delete_file,
    file_for_workspace,
    list_directory,
    read_preview,
    rename_file,
    search_files,
    upload_file,
)


def _require_file_storage(workspace, file_obj) -> None:
    if path_services.is_s3_path(file_obj.path) and not path_services.is_s3_mounted(workspace):
        raise StorageUnavailable("S3 storage is not mounted for this workspace.")


class FileListView(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        rel, entries = list_directory(workspace, request.query_params.get("path", ""))
        return Response(
            {
                "path": canonical_path(rel),
                "relative_path": rel,
                "entries": DirectoryEntrySerializer(entries, many=True).data,
            }
        )


class FileUploadView(APIView):
    def post(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        uploaded = request.FILES.get("file")
        if uploaded is None:
            raise ValidationError({"file": ["This field is required."]})
        file_obj = upload_file(workspace, request.data.get("path", ""), uploaded)
        return Response(
            WorkspaceFileSerializer(file_obj).data, status=status.HTTP_201_CREATED
        )


class DirectoryCreateView(APIView):
    def post(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        serializer = PathSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rel = create_directory(workspace, serializer.validated_data["path"])
        return Response({"path": canonical_path(rel)}, status=status.HTTP_201_CREATED)


class DirectoryDeleteView(APIView):
    def post(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        serializer = PathSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rel = delete_directory(workspace, serializer.validated_data["path"])
        return Response({"path": canonical_path(rel)}, status=status.HTTP_200_OK)


class DirectoryDownloadView(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        serializer = PathSerializer(data={"path": request.query_params.get("path", "")})
        serializer.is_valid(raise_exception=True)
        rel, chunks = stream_directory_zip(
            workspace, serializer.validated_data["path"]
        )
        response = StreamingHttpResponse(chunks, content_type="application/zip")
        response["Content-Disposition"] = content_disposition_header(
            True, f"{display_name(rel)}.zip"
        )
        response["Cache-Control"] = "no-store"
        return response


class FileDetailView(APIView):
    def get(self, request, workspace_id, file_id):
        workspace = workspace_for_user(request.user, workspace_id)
        file_obj = file_for_workspace(workspace, file_id)
        return Response(WorkspaceFileSerializer(file_obj).data)

    def patch(self, request, workspace_id, file_id):
        workspace = workspace_for_user(request.user, workspace_id)
        file_obj = file_for_workspace(workspace, file_id)
        serializer = RenameFileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        file_obj = rename_file(
            workspace,
            file_obj,
            name=serializer.validated_data.get("name"),
            path=serializer.validated_data.get("path"),
        )
        return Response(WorkspaceFileSerializer(file_obj).data)

    def delete(self, request, workspace_id, file_id):
        workspace = workspace_for_user(request.user, workspace_id)
        file_obj = file_for_workspace(workspace, file_id)
        delete_file(workspace, file_obj)
        return Response(status=status.HTTP_204_NO_CONTENT)


class FileContentView(APIView):
    def get(self, request, workspace_id, file_id):
        workspace = workspace_for_user(request.user, workspace_id)
        file_obj = file_for_workspace(workspace, file_id)
        content, truncated, size = read_preview(workspace, file_obj)
        return Response(
            {
                "file_id": file_obj.id,
                "path": file_obj.path,
                "name": display_name(file_obj.path),
                "canonical_path": canonical_path(file_obj.path),
                "content": content,
                "truncated": truncated,
                "size_bytes": size,
            }
        )


class FileDownloadView(APIView):
    def get(self, request, workspace_id, file_id):
        workspace = workspace_for_user(request.user, workspace_id)
        file_obj = file_for_workspace(workspace, file_id)
        _require_file_storage(workspace, file_obj)
        _, host = resolve_workspace_path(
            workspace, file_obj.path, allow_empty=False, must_exist=True
        )
        return FileResponse(
            open(host, "rb"),
            as_attachment=True,
            filename=display_name(file_obj.path),
            content_type="application/octet-stream",
        )


_IMAGE_TYPES = {
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
}


class FileImageView(APIView):
    """Serve PNG/JPEG workspace files inline for safe image previews."""

    def get(self, request, workspace_id, file_id):
        workspace = workspace_for_user(request.user, workspace_id)
        file_obj = file_for_workspace(workspace, file_id)
        extension = os.path.splitext(file_obj.path)[1].lower()
        image_type = _IMAGE_TYPES.get(extension)
        if image_type is None:
            raise UnsupportedPreview("Only PNG and JPEG images can be previewed.")
        content_type, magic_values = image_type
        _require_file_storage(workspace, file_obj)
        _, host = resolve_workspace_path(
            workspace, file_obj.path, allow_empty=False, must_exist=True
        )
        with open(host, "rb") as handle:
            header = handle.read(8)
        if not any(header.startswith(magic) for magic in magic_values):
            raise UnsupportedPreview("File content does not match its image type.")
        response = FileResponse(
            open(host, "rb"),
            as_attachment=False,
            filename=display_name(file_obj.path),
            content_type=content_type,
        )
        response["Cache-Control"] = "private, max-age=60"
        return response


class FileSearchView(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        query = request.query_params.get("q", "").strip()
        if not query:
            return Response([])
        return Response(search_files(workspace, query))
