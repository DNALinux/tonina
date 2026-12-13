from rest_framework import serializers

from .models import Workspace


class WorkspaceSettingsSerializer(serializers.Serializer):
    enabled_tool_ids = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False
    )
    memory_gb = serializers.FloatField(min_value=0.5, max_value=1024, required=False)
    cpu = serializers.FloatField(min_value=0.1, max_value=256, required=False)
    wall_time_seconds = serializers.IntegerField(
        min_value=30, max_value=7 * 24 * 3600, required=False
    )
    agent_instructions = serializers.CharField(
        required=False, allow_blank=True, max_length=20000
    )


class WorkspaceSerializer(serializers.ModelSerializer):
    file_count = serializers.SerializerMethodField()

    class Meta:
        model = Workspace
        fields = [
            "id",
            "name",
            "is_default",
            "settings",
            "file_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_file_count(self, obj) -> int:
        annotated = getattr(obj, "file_count_annotated", None)
        return annotated if annotated is not None else obj.files.count()


class WorkspaceCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    settings = WorkspaceSettingsSerializer(required=False)
    is_default = serializers.BooleanField(required=False, default=False)

    def validate_name(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Workspace name cannot be empty.")
        return value


class WorkspaceUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False)
    is_default = serializers.BooleanField(required=False)

    def validate_name(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Workspace name cannot be empty.")
        return value
