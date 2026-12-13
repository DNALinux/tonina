from django.urls import path

from .views import (
    ApprovePlanView,
    CancelRunView,
    PlanDetailView,
    PlanListCreateView,
    RejectPlanView,
    RunArtifactsView,
    RunDetailView,
    RunListView,
    RunLogsView,
)

plan_urlpatterns = [
    path("", PlanListCreateView.as_view(), name="plan-list"),
    path("<uuid:plan_id>/", PlanDetailView.as_view(), name="plan-detail"),
    path("<uuid:plan_id>/approve/", ApprovePlanView.as_view(), name="plan-approve"),
    path("<uuid:plan_id>/reject/", RejectPlanView.as_view(), name="plan-reject"),
]

run_urlpatterns = [
    path("", RunListView.as_view(), name="run-list"),
    path("<uuid:run_id>/", RunDetailView.as_view(), name="run-detail"),
    path("<uuid:run_id>/logs/", RunLogsView.as_view(), name="run-logs"),
    path("<uuid:run_id>/artifacts/", RunArtifactsView.as_view(), name="run-artifacts"),
    path("<uuid:run_id>/cancel/", CancelRunView.as_view(), name="run-cancel"),
]
