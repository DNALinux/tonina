from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.workspaces.models import Workspace

from .config import (
    S3ConfigError,
    S3ConnectionError,
    clear_overrides,
    load_config,
    preview_config,
    test_connection,
    update_overrides,
)
from .mounts import status_summary
from .serializers import S3SettingsUpdateSerializer


class S3ConfigInvalid(APIException):
    status_code = 400
    default_detail = "Invalid S3 configuration."
    default_code = "invalid_s3_config"


class S3ConnectionFailed(APIException):
    status_code = 400
    default_detail = "S3 connection test failed."
    default_code = "s3_connection_failed"


class S3SettingsView(APIView):
    def get(self, request):
        return Response(load_config().public_dict())

    def patch(self, request):
        serializer = S3SettingsUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        clear_keys = bool(data.pop("clear_keys", False))
        try:
            config = update_overrides(data, clear_keys=clear_keys)
        except S3ConfigError as exc:
            raise S3ConfigInvalid(str(exc)) from exc
        return Response(config.public_dict())

    def delete(self, request):
        config = clear_overrides()
        return Response(config.public_dict())


class S3TestView(APIView):
    def post(self, request):
        serializer = S3SettingsUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        clear_keys = bool(data.pop("clear_keys", False))
        try:
            config = preview_config(data, clear_keys=clear_keys)
            result = test_connection(config)
        except S3ConfigError as exc:
            raise S3ConfigInvalid(str(exc)) from exc
        except S3ConnectionError as exc:
            raise S3ConnectionFailed(str(exc)) from exc
        return Response(result)


class S3StatusView(APIView):
    def get(self, request):
        workspaces = list(
            Workspace.objects.filter(owner=request.user).order_by(
                "-is_default", "name", "created_at"
            )
        )
        return Response(status_summary(workspaces))
