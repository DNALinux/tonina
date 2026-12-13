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
