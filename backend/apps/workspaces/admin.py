from django.contrib import admin

from .models import Workspace


@admin.register(Workspace)
class WorkspaceAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "is_default", "created_at")
    search_fields = ("name", "owner__username")
    readonly_fields = ("id", "directory_name", "created_at", "updated_at")
