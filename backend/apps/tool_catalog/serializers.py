from rest_framework import serializers

from .models import ToolDefinition, ToolVersion


class ToolVersionSerializer(serializers.ModelSerializer):
    tool_slug = serializers.CharField(source="tool.slug", read_only=True)
    tool_name = serializers.CharField(source="tool.name", read_only=True)
    image_ref = serializers.CharField(read_only=True)

    class Meta:
        model = ToolVersion
        fields = [
            "id",
            "tool_slug",
            "tool_name",
            "version",
            "display_name",
            "image_repository",
            "image_tag",
            "image_digest",
            "image_ref",
            "upstream_version",
            "adapter",
            "support_status",
            "parameter_schema",
            "slots",
            "output_groups",
            "resources",
            "network",
            "smoke_command",
            "catalog_revision",
        ]
        read_only_fields = fields


class ToolDefinitionSerializer(serializers.ModelSerializer):
    versions = ToolVersionSerializer(many=True, read_only=True)

    class Meta:
        model = ToolDefinition
        fields = ["id", "slug", "name", "category", "description", "versions"]
        read_only_fields = fields
