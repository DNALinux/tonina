import uuid

from django.db import models


class ToolDefinition(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=80, blank=True, default="")
    description = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:  # pragma: no cover
        return self.name


class ToolVersion(models.Model):
    """A runnable catalog version (one operation on one pinned image)."""

    class SupportStatus(models.TextChoices):
        AVAILABLE = "available", "Available"
        DISABLED = "disabled", "Disabled by admin"
        NOT_INTEGRATED = "not_integrated", "Not yet integrated"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tool = models.ForeignKey(
        ToolDefinition, on_delete=models.CASCADE, related_name="versions"
    )
    version = models.CharField(max_length=60)
    display_name = models.CharField(max_length=160)
    image_repository = models.CharField(max_length=200)
    image_tag = models.CharField(max_length=120)
    image_digest = models.CharField(max_length=120, blank=True, default="")
    upstream_version = models.CharField(max_length=80, blank=True, default="")
    adapter = models.CharField(max_length=80)
    parameter_schema = models.JSONField(default=dict, blank=True)
    slots = models.JSONField(default=list, blank=True)
    output_groups = models.JSONField(default=list, blank=True)
    resources = models.JSONField(default=dict, blank=True)
    network = models.BooleanField(default=False)
    smoke_command = models.JSONField(default=list, blank=True)
    support_status = models.CharField(
        max_length=20,
        choices=SupportStatus.choices,
        default=SupportStatus.AVAILABLE,
    )
    catalog_revision = models.CharField(max_length=80, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["tool__name", "version"]
        constraints = [
            models.UniqueConstraint(
                fields=["tool", "version"], name="unique_tool_version"
            )
        ]

    def __str__(self) -> str:  # pragma: no cover
        return self.display_name

    @property
    def image_ref(self) -> str:
        """Readable name. Tags can move, so run and pull `pinned_ref` instead."""
        return f"{self.image_repository}:{self.image_tag}"

    @property
    def pinned_ref(self) -> str:
        """The exact image, whatever its tag points to now."""
        if not self.image_digest:
            return self.image_ref
        return f"{self.image_repository}@{self.image_digest}"

    @property
    def is_runnable(self) -> bool:
        return self.support_status == self.SupportStatus.AVAILABLE
