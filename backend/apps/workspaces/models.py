import uuid

from django.conf import settings as django_settings
from django.db import models


def workspace_directory_default() -> str:
    return uuid.uuid4().hex


def default_workspace_settings() -> dict:
    return {
        "memory_gb": 4,
        "cpu": 2,
        "wall_time_seconds": 3600,
        "agent_instructions": "",
        "reply_after_runs": True,
    }


class Workspace(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        django_settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="workspaces"
    )
    name = models.CharField(max_length=120)
    directory_name = models.CharField(
        max_length=64, unique=True, default=workspace_directory_default, editable=False
    )
    settings = models.JSONField(default=default_workspace_settings, blank=True)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_default", "name", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["owner"],
                condition=models.Q(is_default=True),
                name="unique_default_workspace_per_owner",
            )
        ]

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.name} ({self.id})"
