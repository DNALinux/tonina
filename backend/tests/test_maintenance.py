from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.events.models import EventRecord
from apps.runs.models import AnalysisRun
from apps.runs.plan_builder import approve_plan, create_plan

from .helpers import make_file, tool_version

pytestmark = pytest.mark.django_db


def _run_with_step(workspace, user):
    f1 = make_file(workspace, "data/r1.fastq", b"@r\nACGT\n+\nIIII\n")
    f2 = make_file(workspace, "data/r2.fastq", b"@r\nACGT\n+\nIIII\n")
    payload = {
        "goal": "QC",
        "steps": [
            {
                "id": "s1",
                "tool_version_id": str(tool_version("fastqc", "0.12.1").id),
                "inputs": {
                    "reads": [{"file_id": str(f1.id)}, {"file_id": str(f2.id)}]
                },
            }
        ],
    }
    return approve_plan(create_plan(workspace, user, payload), user)


def test_prune_events_and_logs(workspace, user):
    now = timezone.now()
    old_event = EventRecord.objects.create(
        workspace=workspace, type="run.started", payload={}
    )
    new_event = EventRecord.objects.create(
        workspace=workspace, type="run.started", payload={}
    )
    EventRecord.objects.filter(pk=old_event.pk).update(
        created_at=now - timedelta(days=40)
    )

    run = _run_with_step(workspace, user)
    step = run.steps.get()
    step.status = "completed"
    step.completed_at = now - timedelta(days=40)
    step.log_tail = "old log"
    step.save(update_fields=["status", "completed_at", "log_tail"])
    recent = run.steps.create(
        index=1,
        step_key="s2",
        tool_version=tool_version("fastqc", "0.12.1"),
        status="completed",
        completed_at=now,
        log_tail="recent log",
    )

    out = StringIO()
    call_command(
        "prune_events", "--days", "14", "--logs-days", "30", stdout=out
    )
    assert not EventRecord.objects.filter(pk=old_event.pk).exists()
    assert EventRecord.objects.filter(pk=new_event.pk).exists()
    step.refresh_from_db()
    recent.refresh_from_db()
    assert step.log_tail == ""
    assert recent.log_tail == "recent log"

    dry = StringIO()
    call_command(
        "prune_events", "--days", "1", "--logs-days", "1", "--dry-run", stdout=dry
    )
    assert "Would delete" in dry.getvalue()
