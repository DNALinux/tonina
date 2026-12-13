from django.contrib import admin

from .models import AgentRun


@admin.register(AgentRun)
class AgentRunAdmin(admin.ModelAdmin):
    list_display = ("conversation", "status", "model", "started_at", "completed_at")
    list_filter = ("status",)
    search_fields = ("hermes_session_id", "model")
    readonly_fields = (
        "id",
        "started_at",
        "completed_at",
        "hermes_session_id",
        "usage",
    )
