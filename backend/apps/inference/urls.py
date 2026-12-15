from django.urls import path

from .views import InferenceModelView, InferenceStatusView

urlpatterns = [
    path("status/", InferenceStatusView.as_view(), name="inference-status"),
    path("model/", InferenceModelView.as_view(), name="inference-model"),
]
