from rest_framework import serializers

from services.paths import canonical_path, display_name

from .models import WorkspaceFile


class WorkspaceFileSerializer(serializers.ModelSerializer):
    file_id = serializers.UUIDField(source="id", read_only=True)
    name = serializers.SerializerMethodField()
    canonical_path = serializers.SerializerMethodField()

    class Meta:
        model = WorkspaceFile
        fields = [
            "file_id",
            "path",
            "name",
            "size_bytes",
            "lifecycle",
            "canonical_path",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_name(self, obj) -> str:
        return display_name(obj.path)

    def get_canonical_path(self, obj) -> str:
        return canonical_path(obj.path)


class DirectoryEntrySerializer(serializers.Serializer):
    file_id = serializers.UUIDField(required=False, allow_null=True)
    path = serializers.CharField()
    name = serializers.CharField()
    kind = serializers.ChoiceField(choices=["file", "dir"])
    size_bytes = serializers.IntegerField()
    lifecycle = serializers.CharField(required=False, allow_null=True)
    canonical_path = serializers.CharField()
    source = serializers.ChoiceField(
        choices=["local", "s3"], required=False, default="local"
    )
    modified_at = serializers.DateTimeField(required=False, allow_null=True)


class PathSerializer(serializers.Serializer):
    path = serializers.CharField(max_length=1024)


class RenameFileSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, required=False)
    path = serializers.CharField(max_length=1024, required=False)

    def validate(self, attrs):
        if bool(attrs.get("name")) == bool(attrs.get("path")):
            raise serializers.ValidationError(
                "Provide exactly one of 'name' or 'path'."
            )
        return attrs
