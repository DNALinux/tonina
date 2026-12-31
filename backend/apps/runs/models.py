import uuid

from django.conf import settings as django_settings
from django.db import models

from apps.tool_catalog.models import ToolVersion
from apps.workspaces.models import Workspace


class AnalysisPlan(models.Model):
    class Status(models.TextChoices):
        PROPOSED = "proposed", "Awaiting approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="plans"
    )
    user = models.ForeignKey(
        django_settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="plans"
    )
    conversation = models.ForeignKey(
        "chat.Conversation",
        on_delete=models.SET_NULL,
        related_name="plans",
        null=True,
        blank=True,
    )
    goal = models.TextField()
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PROPOSED
    )
    steps = models.JSONField(default=list)
    agent_payload = models.JSONField(default=dict)
    stripped_fields = models.JSONField(default=list, blank=True)
    validation = models.JSONField(default=dict, blank=True)
    catalog_revision = models.CharField(max_length=80, blank=True, default="")
    rejection_reason = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:  # pragma: no cover
        return self.goal[:60] or str(self.id)


class AnalysisRun(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        VALIDATING = "validating", "Validating outputs"
        COMPLETED = "completed", "Completed"
        COMPLETED_WITH_WARNINGS = "completed_with_warnings", "Completed with warnings"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"
        INTERRUPTED = "interrupted", "Interrupted"

    class FailureStage(models.TextChoices):
        EXECUTION = "execution", "Execution"
        VALIDATION = "validation", "Validation"
        CANCELLED = "cancelled", "Cancelled"
        INTERRUPTED = "interrupted", "Interrupted"

    class Reply(models.TextChoices):
        """The assistant's automatic reply in the chat the plan came from."""

        NONE = "", "Not needed"
        PENDING = "pending", "Waiting for the run to finish"
        STARTED = "started", "Being written"
        DONE = "done", "Done"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plan = models.ForeignKey(
        AnalysisPlan, on_delete=models.CASCADE, related_name="runs"
    )
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="runs"
    )
    user = models.ForeignKey(
        django_settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="runs"
    )
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.QUEUED
    )
    cancel_requested = models.BooleanField(default=False)
    error = models.TextField(blank=True, default="")
    failure_stage = models.CharField(
        max_length=16, choices=FailureStage.choices, blank=True, default=""
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    provenance = models.JSONField(default=dict, blank=True)
    reply_status = models.CharField(
        max_length=8, choices=Reply.choices, blank=True, default=Reply.NONE
    )
    reply_attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["workspace", "-created_at"])]

    def __str__(self) -> str:  # pragma: no cover
        return f"Run {self.id} ({self.status})"


class RunStep(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        CLAIMED = "claimed", "Claimed"
        PULLING = "pulling", "Pulling image"
        RUNNING = "running", "Running"
        VALIDATING = "validating", "Validating outputs"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"
        INTERRUPTED = "interrupted", "Interrupted"
        SKIPPED = "skipped", "Skipped"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(AnalysisRun, on_delete=models.CASCADE, related_name="steps")
    index = models.PositiveIntegerField()
    step_key = models.CharField(max_length=80)
    tool_version = models.ForeignKey(
        ToolVersion, on_delete=models.PROTECT, related_name="run_steps"
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.QUEUED
    )
    parameters = models.JSONField(default=dict)
    inputs = models.JSONField(default=dict)
    input_paths = models.JSONField(default=dict, blank=True)
    outputs = models.JSONField(default=dict, blank=True)
    command = models.JSONField(default=list, blank=True)
    resources = models.JSONField(default=dict, blank=True)
    network = models.BooleanField(default=False)
    image_tag = models.CharField(max_length=120, blank=True, default="")
    image_digest = models.CharField(max_length=120, blank=True, default="")
    container_name = models.CharField(max_length=160, blank=True, default="")
    exit_code = models.IntegerField(null=True, blank=True)
    validation = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")
    failure_stage = models.CharField(max_length=16, blank=True, default="")
    log_tail = models.TextField(blank=True, default="")
    claimed_by = models.CharField(max_length=120, blank=True, default="")
    claimed_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["run", "index"]
        constraints = [
            models.UniqueConstraint(fields=["run", "index"], name="unique_run_step_index"),
            models.UniqueConstraint(
                fields=["run", "step_key"], name="unique_run_step_key"
            ),
        ]
        indexes = [models.Index(fields=["status", "run", "index"])]

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.run_id}/{self.step_key} ({self.status})"


class RunArtifact(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(
        AnalysisRun, on_delete=models.CASCADE, related_name="artifacts"
    )
    step = models.ForeignKey(
        RunStep, on_delete=models.CASCADE, related_name="artifacts", null=True, blank=True
    )
    workspace_file = models.ForeignKey(
        "files.WorkspaceFile", on_delete=models.CASCADE, related_name="artifacts"
    )
    output_group = models.CharField(max_length=80)
    path = models.CharField(max_length=1024)
    size_bytes = models.BigIntegerField(default=0)
    format = models.CharField(max_length=40, blank=True, default="")
    validation = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["path"]

    def __str__(self) -> str:  # pragma: no cover
        return self.path
