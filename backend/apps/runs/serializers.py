from rest_framework import serializers

from .adapters import step_command
from .models import AnalysisPlan, AnalysisRun, RunArtifact, RunStep
from .references import references_for_steps


class PlanSerializer(serializers.ModelSerializer):
    latest_run = serializers.SerializerMethodField()

    class Meta:
        model = AnalysisPlan
        fields = [
            "id",
            "workspace_id",
            "conversation_id",
            "goal",
            "status",
            "steps",
            "stripped_fields",
            "validation",
            "catalog_revision",
            "rejection_reason",
            "created_at",
            "updated_at",
            "approved_at",
            "rejected_at",
            "latest_run",
        ]
        read_only_fields = fields

    def get_latest_run(self, obj):
        run = obj.runs.order_by("-created_at").first()
        if run is None:
            return None
        steps = list(run.steps.all())
        completed = sum(1 for step in steps if step.status == RunStep.Status.COMPLETED)
        active = next(
            (
                step
                for step in steps
                if step.status
                not in {
                    RunStep.Status.COMPLETED,
                    RunStep.Status.FAILED,
                    RunStep.Status.CANCELLED,
                    RunStep.Status.INTERRUPTED,
                    RunStep.Status.SKIPPED,
                }
            ),
            None,
        )
        return {
            "id": str(run.id),
            "status": run.status,
            "error": run.error,
            "created_at": run.created_at,
            "started_at": run.started_at,
            "completed_at": run.completed_at,
            "step_count": len(steps),
            "steps_completed": completed,
            "current_step": active.step_key if active else "",
            "current_step_status": active.status if active else "",
            "reply_status": run.reply_status,
        }


class RunStepSerializer(serializers.ModelSerializer):
    tool_version_id = serializers.UUIDField(read_only=True)
    tool_display = serializers.CharField(source="tool_version.display_name", read_only=True)
    command = serializers.SerializerMethodField()

    class Meta:
        model = RunStep
        fields = [
            "id",
            "index",
            "step_key",
            "tool_version_id",
            "tool_display",
            "status",
            "parameters",
            "inputs",
            "input_paths",
            "outputs",
            "command",
            "resources",
            "network",
            "image_tag",
            "image_digest",
            "container_name",
            "exit_code",
            "validation",
            "error",
            "failure_stage",
            "log_tail",
            "started_at",
            "completed_at",
        ]
        read_only_fields = fields

    def get_command(self, obj):
        return step_command(obj)


class RunArtifactSerializer(serializers.ModelSerializer):
    file_id = serializers.UUIDField(source="workspace_file_id", read_only=True)

    class Meta:
        model = RunArtifact
        fields = [
            "id",
            "run_id",
            "step_id",
            "file_id",
            "output_group",
            "path",
            "size_bytes",
            "format",
            "validation",
            "created_at",
        ]
        read_only_fields = fields


class RunSerializer(serializers.ModelSerializer):
    steps = RunStepSerializer(many=True, read_only=True)
    plan_id = serializers.UUIDField(read_only=True)
    goal = serializers.CharField(source="plan.goal", read_only=True)
    references = serializers.SerializerMethodField()

    class Meta:
        model = AnalysisRun
        fields = [
            "id",
            "plan_id",
            "goal",
            "workspace_id",
            "status",
            "cancel_requested",
            "error",
            "failure_stage",
            "reply_status",
            "provenance",
            "steps",
            "references",
            "started_at",
            "completed_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_references(self, obj):
        return [
            {"number": index, **reference}
            for index, reference in enumerate(
                references_for_steps(obj.steps.all()), start=1
            )
        ]
