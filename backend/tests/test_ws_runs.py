import pytest
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator

from apps.events.models import EventRecord
from config.asgi import application

pytestmark = pytest.mark.django_db(transaction=True)


async def test_replays_outbox_events(workspace, session_cookie):
    await database_sync_to_async(EventRecord.objects.create)(
        workspace=workspace, type="run.started", payload={"run_id": "r1"}
    )
    communicator = WebsocketCommunicator(
        application,
        f"/ws/runs/{workspace.id}/?last_seen_seq=0",
        headers=[
            (b"host", b"localhost"),
            (b"origin", b"http://localhost"),
            (b"cookie", f"sessionid={session_cookie}".encode()),
        ],
    )
    connected, _ = await communicator.connect()
    assert connected
    ready = await communicator.receive_json_from(timeout=5)
    assert ready["type"] == "ready"
    event = await communicator.receive_json_from(timeout=5)
    assert event["type"] == "run.started", event
    assert event["payload"]["run_id"] == "r1"
    await communicator.disconnect()


async def test_rejects_anonymous(workspace):
    communicator = WebsocketCommunicator(
        application,
        f"/ws/runs/{workspace.id}/",
        headers=[(b"host", b"localhost"), (b"origin", b"http://localhost")],
    )
    connected, code = await communicator.connect()
    assert connected is False
    assert code == 4401
