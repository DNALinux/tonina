from django.urls import path

from .views import S3SettingsView, S3StatusView, S3TestView

urlpatterns = [
    path("settings/", S3SettingsView.as_view(), name="s3-settings"),
    path("test/", S3TestView.as_view(), name="s3-test"),
    path("status/", S3StatusView.as_view(), name="s3-status"),
]
