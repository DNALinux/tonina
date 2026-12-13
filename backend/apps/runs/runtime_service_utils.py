"""Thin imports for views so they do not import the runtime loop at startup."""
from apps.runtime_service.services import request_cancel


def cancel_run(run, client=None):
    return request_cancel(run, client)
