from rest_framework.response import Response
from rest_framework.views import APIView

from .services import inference_status


class InferenceStatusView(APIView):
    def get(self, request):
        return Response(inference_status())
