import pytest
from channels.testing import WebsocketCommunicator
from django.test import Client

from config.asgi import application
from tests.fakes import FakeHermesClient

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def session_cookie(user):
    client = Client()
    assert client.login(username=user.username, password="pw-alice-123")
    return client.cookies["sessionid"].value


async def test_websocket_streams_and_persists(
    conversation, user, session_cookie, monkeypatch
):
    def factory(*args, **kwargs):
        return FakeHermesClient()

    monkeypatch.setattr("apps.chat.services.HermesClient", factory)

    communicator = WebsocketCommunicator(
        application,
        f"/ws/chat/{conversation.id}/",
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

    await communicator.send_json_to(
        {"type": "message.send", "content": "Hello over the socket"}
    )
    types = []
    completed = None
    while True:
        event = await communicator.receive_json_from(timeout=10)
        types.append(event["type"])
        if event["type"] == "message.completed":
            completed = event
            break
        if event["type"] in ("message.failed", "error"):
            break

    assert "message.started" in types
    assert "message.delta" in types
    assert completed is not None
    assert completed["message"]["content"] == "Hello world"
    await communicator.disconnect()


async def test_websocket_rejects_anonymous(conversation):
    communicator = WebsocketCommunicator(
        application,
        f"/ws/chat/{conversation.id}/",
        headers=[(b"host", b"localhost"), (b"origin", b"http://localhost")],
    )
    connected, code = await communicator.connect()
    assert connected is False
    assert code == 4401


class _ReleasableHermesClient:
    def __init__(self, release):
        self.release = release

    async def stream_chat(self, messages, session_id):
        yield {"event": "delta", "text": "partial"}
        await self.release.wait()
        yield {"event": "delta", "text": " done"}
        yield {
            "event": "usage",
            "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
        }


async def test_disconnect_does_not_cancel_generation(
    conversation, user, session_cookie, monkeypatch
):
    import asyncio

    from channels.db import database_sync_to_async
    from apps.chat.models import Message
    from apps.agent.models import AgentRun

    release = asyncio.Event()
    monkeypatch.setattr(
        "apps.chat.services.HermesClient",
        lambda *args, **kwargs: _ReleasableHermesClient(release),
    )
    communicator = WebsocketCommunicator(
        application,
        f"/ws/chat/{conversation.id}/",
        headers=[
            (b"host", b"localhost"),
            (b"origin", b"http://localhost"),
            (b"cookie", f"sessionid={session_cookie}".encode()),
        ],
    )
    connected, _ = await communicator.connect()
    assert connected
    await communicator.receive_json_from(timeout=5)
    await communicator.send_json_to(
        {"type": "message.send", "content": "Keep working"}
    )
    delta = None
    while True:
        event = await communicator.receive_json_from(timeout=5)
        if event["type"] == "message.delta":
            delta = event
            break
    assert delta["delta"] == "partial"
    await communicator.disconnect()
    release.set()

    async def _completed():
        for _ in range(50):
            def check():
                message = Message.objects.filter(
                    conversation=conversation, role=Message.Role.ASSISTANT
                ).order_by("-created_at").first()
                run = AgentRun.objects.filter(conversation=conversation).order_by(
                    "-started_at"
                ).first()
                return message, run

            message, run = await database_sync_to_async(check)()
            if message and message.status == Message.Status.COMPLETE and run:
                return message, run
            await asyncio.sleep(0.05)
        return message, run

    message, run = await _completed()
    assert message.status == Message.Status.COMPLETE
    assert message.content == "partial done"
    assert run.status == AgentRun.Status.COMPLETED


async def test_stop_still_cancels_active_generation(
    conversation, user, session_cookie, monkeypatch
):
    from apps.chat.models import Message

    monkeypatch.setattr(
        "apps.chat.services.HermesClient",
        lambda *args, **kwargs: _NoStopHermesClient(),
    )
    communicator = WebsocketCommunicator(
        application,
        f"/ws/chat/{conversation.id}/",
        headers=[
            (b"host", b"localhost"),
            (b"origin", b"http://localhost"),
            (b"cookie", f"sessionid={session_cookie}".encode()),
        ],
    )
    connected, _ = await communicator.connect()
    assert connected
    await communicator.receive_json_from(timeout=5)
    await communicator.send_json_to({"type": "message.send", "content": "Stop me"})
    while True:
        event = await communicator.receive_json_from(timeout=5)
        if event["type"] == "message.delta":
            break
    await communicator.send_json_to({"type": "message.stop"})
    stopped = None
    while True:
        event = await communicator.receive_json_from(timeout=5)
        if event["type"] == "message.stopped":
            stopped = event
            break
    assert stopped["message"]["status"] == "cancelled"
    assert "partial" in stopped["message"]["content"]
    await communicator.disconnect()


class _NoStopHermesClient:
    async def stream_chat(self, messages, session_id):
        import asyncio

        yield {"event": "delta", "text": "partial"}
        await asyncio.sleep(3600)
