from django.contrib import admin

from .models import AnalysisPlan, AnalysisRun, RunArtifact, RunStep


class AnalysisRunInline(admin.TabularInline):
    model = AnalysisRun
    extra = 0
    fields = ("id", "status", "created_at")
    readonly_fields = ("id", "created_at")
    show_change_link = True


@admin.register(AnalysisPlan)
class AnalysisPlanAdmin(admin.ModelAdmin):
    list_display = ("goal", "workspace", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("goal", "workspace__name")
    readonly_fields = ("id", "created_at", "updated_at", "steps", "validation")
    inlines = [AnalysisRunInline]


class RunStepInline(admin.TabularInline):
    model = RunStep
    extra = 0
    fields = ("index", "step_key", "tool_version", "status", "exit_code")
    readonly_fields = fields
    show_change_link = True


@admin.register(AnalysisRun)
class AnalysisRunAdmin(admin.ModelAdmin):
    list_display = ("id", "workspace", "status", "failure_stage", "created_at")
    list_filter = ("status", "failure_stage")
    readonly_fields = ("id", "provenance", "created_at", "updated_at")
    inlines = [RunStepInline]


@admin.register(RunStep)
class RunStepAdmin(admin.ModelAdmin):
    list_display = ("run", "index", "step_key", "status", "exit_code")
    list_filter = ("status",)
    readonly_fields = ("id", "validation", "log_tail")


@admin.register(RunArtifact)
class RunArtifactAdmin(admin.ModelAdmin):
    list_display = ("path", "run", "output_group", "size_bytes", "format")
    search_fields = ("path",)
    readonly_fields = ("id", "created_at")
