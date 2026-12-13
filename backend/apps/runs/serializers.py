from rest_framework import serializers

from .models import AnalysisPlan, AnalysisRun, RunArtifact, RunStep


class PlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnalysisPlan
        fields = [
            "id",
            "workspace_id",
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
        ]
        read_only_fields = fields


class RunStepSerializer(serializers.ModelSerializer):
    tool_version_id = serializers.UUIDField(read_only=True)
    tool_display = serializers.CharField(source="tool_version.display_name", read_only=True)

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
            "provenance",
            "steps",
            "started_at",
            "completed_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields
