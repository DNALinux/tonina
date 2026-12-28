import pytest

from apps.agent.models import AgentRun
from apps.chat.models import Conversation, Message
from apps.chat.services import system_prompt_for
from tests.fakes import FakeHermesClient

pytestmark = pytest.mark.django_db


@pytest.fixture
def fake_hermes(monkeypatch):
    def factory(*args, **kwargs):
        return FakeHermesClient()

    monkeypatch.setattr("apps.chat.services.HermesClient", factory)
    return factory


def conversations_url(workspace):
    return f"/api/v1/workspaces/{workspace.id}/conversations/"


def detail_url(workspace, conversation):
    return f"/api/v1/workspaces/{workspace.id}/conversations/{conversation.id}/"


def messages_url(workspace, conversation):
    return detail_url(workspace, conversation) + "messages/"


def test_conversation_crud_and_search(auth_client, workspace):
    created = auth_client.post(conversations_url(workspace), {"title": ""}, format="json")
    assert created.status_code == 201
    conversation_id = created.data["id"]

    renamed = auth_client.patch(
        detail_url(workspace, type("C", (), {"id": conversation_id})()),
        {"title": "Genome assembly notes"},
        format="json",
    )
    assert renamed.status_code == 200
    assert renamed.data["title"] == "Genome assembly notes"

    conversation = Conversation.objects.get(pk=conversation_id)
    Message.objects.create(
        conversation=conversation,
        role=Message.Role.USER,
        content="needle in the transcript",
        status=Message.Status.COMPLETE,
    )
    found = auth_client.get(conversations_url(workspace), {"q": "needle"})
    assert found.status_code == 200
    assert [item["id"] for item in found.data] == [conversation_id]

    listing = auth_client.get(conversations_url(workspace))
    assert listing.data[0]["message_count"] == 1

    deleted = auth_client.delete(
        detail_url(workspace, type("C", (), {"id": conversation_id})())
    )
    assert deleted.status_code == 204
    assert not Conversation.objects.filter(pk=conversation_id).exists()


def test_conversation_isolation(workspace, conversation, other_client):
    assert other_client.get(conversations_url(workspace)).status_code == 404
    assert other_client.get(detail_url(workspace, conversation)).status_code == 404


def test_rest_send_message_persists_turn(
    auth_client, workspace, conversation, fake_hermes
):
    response = auth_client.post(
        messages_url(workspace, conversation),
        {"content": "Hello there"},
        format="json",
    )
    assert response.status_code == 200
    assert response.data["turn_status"] == "completed"
    assert response.data["assistant_message"]["content"] == "Hello world"
    assert response.data["assistant_message"]["status"] == "complete"

    conversation.refresh_from_db()
    assert conversation.title == "Hello there"
    assert conversation.hermes_session_id
    assert conversation.messages.count() == 2
    run = AgentRun.objects.get(conversation=conversation)
    assert run.status == AgentRun.Status.COMPLETED
    assert run.usage["total_tokens"] == 4


def test_empty_and_oversized_messages_rejected(
    auth_client, workspace, conversation, fake_hermes, settings
):
    empty = auth_client.post(
        messages_url(workspace, conversation), {"content": "   "}, format="json"
    )
    assert empty.status_code == 400

    settings.DNALINUX_CHAT_MAX_INPUT_CHARS = 5
    too_long = auth_client.post(
        messages_url(workspace, conversation), {"content": "too long"}, format="json"
    )
    assert too_long.status_code == 400


def test_busy_conversation_rejects_second_turn(
    auth_client, workspace, conversation, fake_hermes
):
    AgentRun.objects.create(
        conversation=conversation,
        hermes_session_id="session",
        model="hermes-agent",
        status=AgentRun.Status.RUNNING,
    )
    response = auth_client.post(
        messages_url(workspace, conversation), {"content": "hello"}, format="json"
    )
    assert response.status_code == 409
    assert response.data["error"]["code"] == "chat_busy"
    assert conversation.messages.count() == 0


def test_regenerate_replaces_last_assistant(
    auth_client, workspace, conversation, fake_hermes
):
    first = auth_client.post(
        messages_url(workspace, conversation), {"content": "hello"}, format="json"
    )
    assert first.status_code == 200
    assert conversation.messages.filter(role=Message.Role.ASSISTANT).count() == 1

    response = auth_client.post(
        detail_url(workspace, conversation) + "regenerate/", {}, format="json"
    )
    assert response.status_code == 200
    assert response.data["turn_status"] == "completed"
    assert conversation.messages.filter(role=Message.Role.ASSISTANT).count() == 1
    assert conversation.messages.filter(role=Message.Role.USER).count() == 1
    assert (
        conversation.messages.filter(role=Message.Role.ASSISTANT).get().content
        == "Hello world"
    )


def test_message_history(auth_client, workspace, conversation):
    Message.objects.create(
        conversation=conversation,
        role=Message.Role.USER,
        content="first",
        status=Message.Status.COMPLETE,
    )
    Message.objects.create(
        conversation=conversation,
        role=Message.Role.ASSISTANT,
        content="second",
        status=Message.Status.COMPLETE,
    )
    response = auth_client.get(messages_url(workspace, conversation))
    assert response.status_code == 200
    assert [message["content"] for message in response.data] == ["first", "second"]
    assert response.data[0]["role"] == "user"


def test_send_requires_workspace_ownership(workspace, conversation, other_client):
    response = other_client.post(
        messages_url(workspace, conversation), {"content": "hello"}, format="json"
    )
    assert response.status_code == 404


def test_system_prompt_includes_workspace_and_tool_guidance(workspace, conversation):
    prompt = system_prompt_for(conversation)
    assert str(workspace.id) in prompt
    assert "propose_analysis" in prompt
    assert "list_tools" in prompt
    assert "skills/hermes" in prompt
    assert "Never claim a plan was approved" in prompt
    assert "write_text_file" in prompt
    assert "Available Tonina skills" in prompt
    assert "geo-gsm-download" in prompt
    assert "mcp__dnalinux__get_skill" in prompt
    assert "tool_search" in prompt
    assert "fetch_url_text" in prompt
    assert "must NOT be sent workspace_id" in prompt


def test_system_prompt_auto_loads_matching_skill_guidance(workspace, conversation):
    geo_prompt = system_prompt_for(
        conversation, "Download GSM5821748 and GSM5821749"
    )
    assert "Auto-loaded Tonina skill guidance" in geo_prompt
    assert "Skill: geo-gsm-download" in geo_prompt
    assert "https://ftp.ncbi.nlm.nih.gov/geo/samples/GSM5821nnn/GSM5821748/suppl/" in geo_prompt

    seurat_prompt = system_prompt_for(
        conversation, "Load processed 10x matrix and create seurat object"
    )
    assert "Skill: seurat-load-qc" in seurat_prompt
    assert "Seurat Load + Cell-Level QC" in seurat_prompt

    unrelated = system_prompt_for(conversation, "Hello there")
    assert "Auto-loaded Tonina skill guidance" not in unrelated
