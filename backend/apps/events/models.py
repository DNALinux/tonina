from django.db import models
from django.utils import timezone

from apps.workspaces.models import Workspace


class EventRecord(models.Model):
    """Append-only outbox for events produced by the Runtime Service."""

    seq = models.BigAutoField(primary_key=True)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="events"
    )
    type = models.CharField(max_length=80)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["seq"]
        indexes = [models.Index(fields=["workspace", "seq"])]


def record_event(workspace, event_type: str, payload: dict) -> EventRecord:
    return EventRecord.objects.create(
        workspace=workspace, type=event_type, payload=payload
    )
