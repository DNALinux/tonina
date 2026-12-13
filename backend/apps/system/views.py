import platform

import django
from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.files.models import WorkspaceFile
from apps.workspaces.models import Workspace
from services.paths import workspace_base_root


def health(request):
    return JsonResponse({"status": "ok"})


class SystemStatusView(APIView):
    """Sanitized diagnostics for the About & Diagnostics settings tab."""

    def get(self, request):
        journal_mode = None
        database_size = None
        try:
            with connection.cursor() as cursor:
                cursor.execute("PRAGMA journal_mode;")
                journal_mode = cursor.fetchone()[0]
                cursor.execute("PRAGMA page_count;")
                page_count = cursor.fetchone()[0]
                cursor.execute("PRAGMA page_size;")
                page_size = cursor.fetchone()[0]
                database_size = page_count * page_size
        except Exception:
            journal_mode = "unknown"

        files = WorkspaceFile.objects.filter(workspace__owner=request.user)
        root = workspace_base_root()

        return Response(
            {
                "app_version": settings.DNALINUX_APP_VERSION,
                "django_version": django.get_version(),
                "python_version": platform.python_version(),
                "debug": settings.DEBUG,
                "server_time": timezone.now(),
                "database": {
                    "engine": "sqlite",
                    "journal_mode": journal_mode,
                    "size_bytes": database_size,
                },
                "storage": {
                    "workspace_root_configured": True,
                    "workspace_root_exists": root.exists(),
                },
                "workspaces": Workspace.objects.filter(owner=request.user).count(),
                "files": {
                    "present": files.filter(
                        lifecycle=WorkspaceFile.Lifecycle.PRESENT
                    ).count(),
                    "missing": files.filter(
                        lifecycle=WorkspaceFile.Lifecycle.MISSING
                    ).count(),
                },
            }
        )
