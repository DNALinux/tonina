import uuid

from django.db import models

from apps.workspaces.models import Workspace


class WorkspaceFile(models.Model):
    """Stable identity for a file the system can plan against.

    Paths are display/location; ``id`` (exposed as ``file_id``) is the identity.
    """

    class Lifecycle(models.TextChoices):
        PRESENT = "present", "Present"
        MISSING = "missing", "Missing"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="files")
    path = models.CharField(max_length=1024)
    size_bytes = models.BigIntegerField(default=0)
    checksum = models.CharField(max_length=128, blank=True, default="")
    lifecycle = models.CharField(
        max_length=16, choices=Lifecycle.choices, default=Lifecycle.PRESENT
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["path"]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "path"], name="unique_file_path_per_workspace"
            )
        ]
        indexes = [models.Index(fields=["workspace", "path"])]

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.path} ({self.id})"
