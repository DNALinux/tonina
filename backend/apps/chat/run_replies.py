"""Replies the assistant writes by itself when a run ends.

Approving a plan that came from a chat marks its run as needing a reply. The
Runtime Service is a separate process, so the web process checks the database
for runs that ended. It writes the reply because it owns the chat connections:
the text streams in like any other answer and Stop works.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from channels.db import database_sync_to_async
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.agent.models import AgentRun
from apps.runs.models import AnalysisRun
from apps.workspaces.services import replies_after_runs

from .models import Message
from .services import ChatBusy, start_turn_sync
from .turns import active_task, start_task, stream_to_chat

logger = logging.getLogger(__name__)

# The first try, and one more if Tonina restarted before the reply was finished.
MAX_ATTEMPTS = 2

_ENDED = [
    AnalysisRun.Status.COMPLETED,
    AnalysisRun.Status.COMPLETED_WITH_WARNINGS,
    AnalysisRun.Status.FAILED,
    AnalysisRun.Status.INTERRUPTED,
    AnalysisRun.Status.CANCELLED,
]

_watcher: asyncio.Task | None = None


def due_replies() -> list[AnalysisRun]:
    """Ended runs to reply to, oldest first. Drops the ones that need none."""
    runs = (
        AnalysisRun.objects.filter(
            reply_status=AnalysisRun.Reply.PENDING,
            status__in=_ENDED,
            # The last log lines are saved just after the run is marked as ended.
            completed_at__lte=timezone.now() - timedelta(seconds=1),
        )
        .select_related("plan", "workspace")
        .order_by("completed_at")
    )
    due = []
    for run in runs:
        # A stopped container can also end as failed, so look at the request too.
        cancelled = run.cancel_requested or run.status == AnalysisRun.Status.CANCELLED
        if (
            cancelled
            or run.plan.conversation_id is None
            or not replies_after_runs(run.workspace)
        ):
            AnalysisRun.objects.filter(pk=run.pk).update(
                reply_status=AnalysisRun.Reply.NONE
            )
        else:
            due.append(run)
    return due


def recover_interrupted() -> None:
    """Handle replies that a previous web process left unfinished.

    Call it only before this process starts any reply.
    """
    for run in AnalysisRun.objects.filter(reply_status=AnalysisRun.Reply.STARTED):
        messages = Message.objects.filter(metadata__run_id=str(run.pk))
        unfinished = messages.filter(status=Message.Status.STREAMING)
        with transaction.atomic():
            AgentRun.objects.filter(
                conversation__in=unfinished.values("conversation"),
                status=AgentRun.Status.RUNNING,
            ).update(
                status=AgentRun.Status.FAILED,
                error="Tonina restarted during this reply.",
                completed_at=timezone.now(),
            )
            if run.reply_attempts < MAX_ATTEMPTS:
                messages.delete()
                status = AnalysisRun.Reply.PENDING
            else:
                unfinished.update(
                    status=Message.Status.FAILED,
                    error="Tonina restarted before the reply was finished.",
                )
                status = AnalysisRun.Reply.DONE
            AnalysisRun.objects.filter(pk=run.pk).update(reply_status=status)


async def start_due_replies() -> None:
    for run in await database_sync_to_async(due_replies)():
        conversation_id = str(run.plan.conversation_id)
        # A conversation that is busy is tried again at the next check.
        if active_task(conversation_id) is None:
            start_task(conversation_id, _reply(run, conversation_id))


async def _reply(run: AnalysisRun, conversation_id: str) -> None:
    try:
        ctx = await database_sync_to_async(start_turn_sync)(
            conversation_id, run.workspace.owner_id, report_run=run
        )
    except ChatBusy:
        return
    except Exception:  # noqa: BLE001 - do not try the same run forever
        logger.exception("Could not start the reply to run %s", run.pk)
        await AnalysisRun.objects.filter(pk=run.pk).aupdate(
            reply_status=AnalysisRun.Reply.DONE
        )
        return
    await stream_to_chat(ctx)


async def _watch() -> None:
    recovered = False
    while True:
        try:
            if not recovered:
                await database_sync_to_async(recover_interrupted)()
                recovered = True
            await start_due_replies()
        except Exception:  # noqa: BLE001 - keep checking
            logger.exception("Could not check for runs that need a reply")
        await asyncio.sleep(settings.DNALINUX_RUN_REPLY_POLL_SECONDS)


def ensure_watching() -> None:
    """Start the check on the server's event loop, once.

    The ASGI server has no startup hook, so requests call this. Approving a plan
    is a request, so the check is always running when a run can end.
    """
    global _watcher
    if _watcher is None or _watcher.done():
        _watcher = asyncio.create_task(_watch())
