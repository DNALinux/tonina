import uuid

from django.db import models


class AgentRun(models.Model):
    """One assistant turn against Hermes.

    Recorded so every answer can be traced to the Hermes session and model that
    produced it. Token deltas are not persisted individually.
    """

    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"
        UNKNOWN = "unknown", "Unknown"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(
        "chat.Conversation", on_delete=models.CASCADE, related_name="agent_runs"
    )
    hermes_session_id = models.CharField(max_length=128, blank=True, default="")
    model = models.CharField(max_length=200, blank=True, default="")
    provider = models.CharField(max_length=120, blank=True, default="")
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.RUNNING
    )
    usage = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    tonina_revision = models.CharField(max_length=120, blank=True, default="")
    prompt_revision = models.CharField(max_length=120, blank=True, default="")

    class Meta:
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["conversation", "started_at"])]

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.conversation_id} {self.status} ({self.id})"
