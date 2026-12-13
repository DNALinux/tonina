from django.urls import path

from .views import InferenceStatusView

urlpatterns = [
    path("status/", InferenceStatusView.as_view(), name="inference-status"),
]
