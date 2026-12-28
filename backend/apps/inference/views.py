from rest_framework.response import Response
from rest_framework.views import APIView

from .services import (
    ModelConfigurationError,
    change_model,
    inference_status,
    model_configuration,
    refresh_anthropic_models,
)


class InferenceStatusView(APIView):
    def get(self, request):
        return Response(inference_status())


class InferenceModelView(APIView):
    def get(self, request):
        return Response(model_configuration())

    def put(self, request):
        try:
            payload = change_model(
                request.data.get("model"),
                provider=request.data.get("provider"),
                api_key=request.data.get("api_key"),
            )
        except ModelConfigurationError as exc:
            return Response(
                {"error": {"code": exc.code, "message": exc.message}},
                status=exc.status_code,
            )
        return Response(payload)


class InferenceModelRefreshView(APIView):
    def post(self, request):
        try:
            payload = refresh_anthropic_models()
        except ModelConfigurationError as exc:
            return Response(
                {"error": {"code": exc.code, "message": exc.message}},
                status=exc.status_code,
            )
        return Response(payload)
