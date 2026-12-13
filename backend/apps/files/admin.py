from django.contrib import admin

from .models import WorkspaceFile


@admin.register(WorkspaceFile)
class WorkspaceFileAdmin(admin.ModelAdmin):
    list_display = ("path", "workspace", "lifecycle", "size_bytes", "updated_at")
    list_filter = ("lifecycle",)
    search_fields = ("path",)
    readonly_fields = ("id", "created_at", "updated_at")
