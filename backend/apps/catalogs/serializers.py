from rest_framework import serializers

from .services import EXPORT_FORMAT, EXPORT_VERSION


class _Names(serializers.ListField):
    def __init__(self, **kwargs):
        super().__init__(
            child=serializers.CharField(max_length=100), max_length=500, **kwargs
        )


class CatalogSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    description = serializers.CharField(
        max_length=300, allow_blank=True, required=False, default=""
    )
    skills = _Names(required=False, default=list)
    tools = _Names(required=False, default=list)

    def validate(self, attrs):
        if not attrs["skills"] and not attrs["tools"]:
            raise serializers.ValidationError("Pick at least one skill or tool.")
        return attrs


class CatalogImportSerializer(CatalogSerializer):
    format = serializers.ChoiceField(choices=[EXPORT_FORMAT])
    version = serializers.IntegerField(min_value=1, max_value=EXPORT_VERSION)


class SelectionSerializer(serializers.Serializer):
    everything = serializers.BooleanField()
    selected = serializers.ListField(
        child=serializers.CharField(max_length=80),
        max_length=200,
        required=False,
        default=list,
    )


class RemoveImagesSerializer(serializers.Serializer):
    refs = serializers.ListField(
        child=serializers.CharField(max_length=400), min_length=1, max_length=200
    )
