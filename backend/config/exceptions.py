"""Normalize API errors to a stable, sanitized shape."""

from rest_framework.views import exception_handler


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None

    data = response.data
    code = getattr(exc, "default_code", "error")
    if isinstance(data, dict) and set(data.keys()) == {"detail"}:
        message = str(data["detail"])
    else:
        message = data
    response.data = {"error": {"code": code, "message": message}}
    return response
