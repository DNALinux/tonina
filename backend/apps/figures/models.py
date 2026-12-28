import uuid

from django.conf import settings as django_settings
from django.db import models

from apps.files.models import WorkspaceFile
from apps.workspaces.models import Workspace


class FigureWorkflow(models.Model):
    """A user-owned draft for an authored BioFigure workflow.

    Draft files live in app storage, never in the workspace. Submitting a
    validated draft seals a revision, queues the isolated worker, and the
    rendered artifacts are published back into the workspace automatically.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Rendering"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Render failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="figure_workflows"
    )
    user = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="figure_workflows",
    )
    conversation = models.ForeignKey(
        "chat.Conversation",
        on_delete=models.SET_NULL,
        related_name="figure_workflows",
        null=True,
        blank=True,
    )
    goal = models.TextField()
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.DRAFT
    )
    last_validation = models.JSONField(default=dict, blank=True)
    last_validated_at = models.DateTimeField(null=True, blank=True)
    preparation_receipt = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["workspace", "-created_at"]),
            models.Index(fields=["user", "status"]),
        ]

    def __str__(self):  # pragma: no cover
        return f"Figure workflow {self.id} ({self.status})"


class FigureDraftFile(models.Model):
    workflow = models.ForeignKey(
        FigureWorkflow, on_delete=models.CASCADE, related_name="draft_files"
    )
    path = models.CharField(max_length=255)
    content = models.TextField()
    sha256 = models.CharField(max_length=64)
    size_bytes = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["path"]
        constraints = [
            models.UniqueConstraint(
                fields=["workflow", "path"], name="unique_figure_draft_path"
            )
        ]


class FigureInput(models.Model):
    workflow = models.ForeignKey(
        FigureWorkflow, on_delete=models.CASCADE, related_name="inputs"
    )
    workspace_file = models.ForeignKey(
        WorkspaceFile,
        on_delete=models.SET_NULL,
        related_name="figure_inputs",
        null=True,
        blank=True,
    )
    file_id = models.UUIDField()
    path = models.CharField(max_length=1024)
    role = models.CharField(max_length=40, default="data")
    size_bytes = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["path"]
        constraints = [
            models.UniqueConstraint(
                fields=["workflow", "file_id"], name="unique_figure_input_file"
            )
        ]


class FigureRevision(models.Model):
    """Immutable snapshot of draft files and inputs bound to one render."""

    class Status(models.TextChoices):
        SEALED = "sealed", "Sealed"
        SUPERSEDED = "superseded", "Superseded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workflow = models.ForeignKey(
        FigureWorkflow, on_delete=models.CASCADE, related_name="revisions"
    )
    number = models.PositiveIntegerField()
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.SEALED
    )
    files = models.JSONField(default=list)
    inputs = models.JSONField(default=list)
    entrypoint = models.CharField(max_length=255)
    interpreter = models.CharField(max_length=32)
    validation = models.JSONField(default=dict, blank=True)
    image_repository = models.CharField(max_length=200)
    image_tag = models.CharField(max_length=120)
    image_digest = models.CharField(max_length=128)
    limits = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    sealed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(
                fields=["workflow", "number"],
                name="unique_figure_revision_number",
            )
        ]


class FigureRun(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Rendering"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    revision = models.OneToOneField(
        FigureRevision, on_delete=models.CASCADE, related_name="run"
    )
    workflow = models.ForeignKey(
        FigureWorkflow, on_delete=models.CASCADE, related_name="runs"
    )
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="figure_runs"
    )
    user = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="figure_runs",
    )
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.QUEUED
    )
    image_digest = models.CharField(max_length=128, blank=True, default="")
    container_name = models.CharField(max_length=120, blank=True, default="")
    exit_code = models.IntegerField(null=True, blank=True)
    logs = models.TextField(blank=True, default="")
    error = models.TextField(blank=True, default="")
    artifacts = models.JSONField(default=list, blank=True)
    published_paths = models.JSONField(default=list, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    trusted_preflight = models.JSONField(default=dict, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"])]

