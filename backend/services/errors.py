"""Domain errors exposed through the REST API with stable status codes."""

from rest_framework import status
from rest_framework.exceptions import APIException


class InvalidPath(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Invalid workspace path."
    default_code = "invalid_path"


class PathNotFound(APIException):
    status_code = status.HTTP_404_NOT_FOUND
    default_detail = "Path not found."
    default_code = "not_found"


class FileConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "A file or directory already exists at that path."
    default_code = "conflict"


class UploadTooLarge(APIException):
    status_code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    default_detail = "Upload exceeds the configured size limit."
    default_code = "upload_too_large"


class UnsupportedPreview(APIException):
    status_code = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
    default_detail = "This file type is not previewable."
    default_code = "unsupported_preview"


class StorageUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "External storage is not available."
    default_code = "storage_unavailable"
