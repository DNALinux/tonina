from django.urls import include, path

from .views import WorkspaceDetailView, WorkspaceListCreateView, WorkspaceSettingsView

urlpatterns = [
    path("", WorkspaceListCreateView.as_view(), name="workspace-list"),
    path("<uuid:workspace_id>/", WorkspaceDetailView.as_view(), name="workspace-detail"),
    path(
        "<uuid:workspace_id>/settings/",
        WorkspaceSettingsView.as_view(),
        name="workspace-settings",
    ),
    path("<uuid:workspace_id>/files/", include("apps.files.urls")),
    path("<uuid:workspace_id>/conversations/", include("apps.chat.urls")),
]
