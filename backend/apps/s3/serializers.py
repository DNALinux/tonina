from rest_framework import serializers


class S3SettingsUpdateSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(required=False)
    bucket = serializers.CharField(required=False, allow_blank=True, max_length=255)
    prefix = serializers.CharField(required=False, allow_blank=True, max_length=512)
    region = serializers.CharField(required=False, allow_blank=True, max_length=64)
    endpoint_url = serializers.CharField(
        required=False, allow_blank=True, max_length=512
    )
    access_key_id = serializers.CharField(
        required=False, allow_blank=True, max_length=256, write_only=True
    )
    secret_access_key = serializers.CharField(
        required=False, allow_blank=True, max_length=1024, write_only=True
    )
    force_path_style = serializers.BooleanField(required=False)
    clear_keys = serializers.BooleanField(required=False, default=False)
