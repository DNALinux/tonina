import asyncio

import pytest
from channels.db import database_sync_to_async

from apps.agent.hermes import HermesError
from apps.agent.models import AgentRun
from apps.chat.models import Message
from apps.chat.services import start_turn_sync, stream_turn
from tests.fakes import BlockingHermesClient, FakeHermesClient

pytestmark = pytest.mark.django_db(transaction=True)


async def _start(conversation, user, content="hello"):
    return await database_sync_to_async(start_turn_sync)(
        conversation.id, user.id, content
    )


async def test_stream_turn_completes_and_persists(conversation, user):
    ctx = await _start(conversation, user)
    events = [event async for event in stream_turn(ctx, client=FakeHermesClient())]
    assert [event["type"] for event in events][-1] == "completed"
    assert "".join(
        event["delta"] for event in events if event["type"] == "delta"
    ) == "Hello world"

    message = await database_sync_to_async(Message.objects.get)(
        pk=ctx["assistant_message_id"]
    )
    assert message.status == Message.Status.COMPLETE
    assert message.content == "Hello world"
    assert message.usage["total_tokens"] == 4

    run = await database_sync_to_async(AgentRun.objects.get)(pk=ctx["run_id"])
    assert run.status == AgentRun.Status.COMPLETED


async def test_stream_turn_records_failure(conversation, user):
    ctx = await _start(conversation, user)
    client = FakeHermesClient(error=HermesError("upstream exploded"))
    events = [event async for event in stream_turn(ctx, client=client)]
    assert events[-1]["type"] == "error"
    assert "upstream exploded" in events[-1]["error"]

    message = await database_sync_to_async(Message.objects.get)(
        pk=ctx["assistant_message_id"]
    )
    assert message.status == Message.Status.FAILED
    assert message.content == "Hello world"  # partial text is kept honestly

    run = await database_sync_to_async(AgentRun.objects.get)(pk=ctx["run_id"])
    assert run.status == AgentRun.Status.FAILED


async def test_stream_turn_cancellation_finalizes(conversation, user):
    ctx = await _start(conversation, user)
    events = []

    async def consume():
        async for event in stream_turn(ctx, client=BlockingHermesClient()):
            events.append(event)

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.15)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert events[-1]["type"] == "stopped"
    message = await database_sync_to_async(Message.objects.get)(
        pk=ctx["assistant_message_id"]
    )
    assert message.status == Message.Status.CANCELLED
    assert message.content == "partial"

    run = await database_sync_to_async(AgentRun.objects.get)(pk=ctx["run_id"])
    assert run.status == AgentRun.Status.CANCELLED
