from django.urls import path

from .views import (
    ApproveRevisionView,
    FigureStatusView,
    FigureWorkflowDetailView,
    FigureWorkflowListView,
    RejectRevisionView,
    ReviewRunView,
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
        "revisions/<uuid:revision_id>/approve/",
        ApproveRevisionView.as_view(),
        name="figures-revision-approve",
    ),
    path(
        "revisions/<uuid:revision_id>/reject/",
        RejectRevisionView.as_view(),
        name="figures-revision-reject",
    ),
    path(
        "runs/<uuid:run_id>/review/",
        ReviewRunView.as_view(),
        name="figures-run-review",
    ),
    path(
        "runs/<uuid:run_id>/files/<path:path>",
        RunFileView.as_view(),
        name="figures-run-file",
    ),
]
