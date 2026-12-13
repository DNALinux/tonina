from django.contrib import admin

from .models import EventRecord


@admin.register(EventRecord)
class EventRecordAdmin(admin.ModelAdmin):
    list_display = ("seq", "workspace", "type", "created_at")
    list_filter = ("type",)
    readonly_fields = ("seq", "workspace", "type", "payload", "created_at")
