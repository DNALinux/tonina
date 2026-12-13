from django.urls import path

from .views import ToolListView, ToolValidateView, ToolVersionDetailView

urlpatterns = [
    path("", ToolListView.as_view(), name="tool-list"),
    path("<uuid:version_id>/", ToolVersionDetailView.as_view(), name="tool-detail"),
    path(
        "<uuid:version_id>/validate/",
        ToolValidateView.as_view(),
        name="tool-validate",
    ),
]
