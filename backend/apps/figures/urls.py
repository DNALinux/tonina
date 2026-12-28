from django.urls import path

from .views import (
    FigureStatusView,
    FigureWorkflowDetailView,
    FigureWorkflowListView,
    RunFileView,
)

urlpatterns = [
    path("status/", FigureStatusView.as_view(), name="figures-status"),
    path("workflows/", FigureWorkflowListView.as_view(), name="figures-workflows"),
    path(
        "workflows/<uuid:workflow_id>/",
        FigureWorkflowDetailView.as_view(),
        name="figures-workflow-detail",
    ),
    path(
        "runs/<uuid:run_id>/files/<path:path>",
        RunFileView.as_view(),
        name="figures-run-file",
    ),
]
