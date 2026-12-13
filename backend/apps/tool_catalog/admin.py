from django.contrib import admin

from .models import ToolDefinition, ToolVersion


class ToolVersionInline(admin.TabularInline):
    model = ToolVersion
    extra = 0
    fields = ("version", "display_name", "adapter", "support_status", "image_tag")


@admin.register(ToolDefinition)
class ToolDefinitionAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "category")
    search_fields = ("name", "slug")
    inlines = [ToolVersionInline]


@admin.register(ToolVersion)
class ToolVersionAdmin(admin.ModelAdmin):
    list_display = (
        "display_name",
        "tool",
        "adapter",
        "support_status",
        "image_tag",
        "catalog_revision",
    )
    list_filter = ("support_status", "tool")
    search_fields = ("display_name", "tool__name", "image_repository")
    readonly_fields = ("id", "created_at", "updated_at")
