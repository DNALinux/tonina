from django.urls import path

from .views import (
    DirectoryCreateView,
    DirectoryDeleteView,
    DirectoryDownloadView,
    FileContentView,
    FileDetailView,
    FileDownloadView,
    FileImageView,
    FileListView,
    FileSearchView,
    FileUploadView,
)

urlpatterns = [
    path("", FileListView.as_view(), name="file-list"),
    path("upload/", FileUploadView.as_view(), name="file-upload"),
    path("mkdir/", DirectoryCreateView.as_view(), name="file-mkdir"),
    path("delete-dir/", DirectoryDeleteView.as_view(), name="file-delete-dir"),
    path(
        "download-dir/",
        DirectoryDownloadView.as_view(),
        name="file-download-dir",
    ),
    path("search/", FileSearchView.as_view(), name="file-search"),
    path("<uuid:file_id>/", FileDetailView.as_view(), name="file-detail"),
    path("<uuid:file_id>/content/", FileContentView.as_view(), name="file-content"),
    path("<uuid:file_id>/download/", FileDownloadView.as_view(), name="file-download"),
    path("<uuid:file_id>/image/", FileImageView.as_view(), name="file-image"),
]
