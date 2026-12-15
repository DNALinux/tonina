import json

import pytest
import yaml

from apps.agent.models import AgentRun
from apps.chat.models import Conversation
from apps.inference.services import ModelConfigurationError

pytestmark = pytest.mark.django_db


def _write_config(tmp_path, *, current="glm-5.3-flash:cloud"):
    path = tmp_path / "config.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "_config_version": 58,
                "model": {
                    "api_key": "secret-value",
                    "base_url": "http://127.0.0.1:11434/v1",
                    "default": current,
                    "provider": "ollama-launch",
                },
                "providers": {
                    "ollama-launch": {
                        "api": "http://127.0.0.1:11434/v1",
                        "default_model": current,
                        "models": [
                            "glm-5.3-flash:cloud",
                            "deepseek-v4.1-flash:1017-cloud",
                        ],
                        "name": "Ollama",
                    }
                },
                "skills": {"external_dirs": ["/home/ubuntu/tonina/skills/hermes"]},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    path.chmod(0o600)
    return path


def _fake_ollama(model):
    return {
        "reachable": True,
        "version": "0.40.22",
        "local_model": False,
        "served": True,
        "tool_calling": True,
        "model_kind": "ollama-hosted",
        "error": None,
    }


def _fake_hermes(model_ref):
    class FakeHermes:
        def status(self):
            return {
                "configured": True,
                "reachable": True,
                "version": "1.0.3",
                "model_alias": "hermes-agent",
                "model": model_ref["model"],
                "provider": "ollama-launch",
                "error": None,
            }

    return FakeHermes


def test_inference_status_requires_auth(api_client):
    assert api_client.get("/api/v1/inference/status/").status_code == 403


def test_inference_status_shape_and_no_secret(auth_client, monkeypatch):
    class FakeHermes:
        def status(self):
            return {
                "configured": True,
                "reachable": True,
                "version": "1.0.3",
                "model_alias": "hermes-agent",
                "model": "glm-5.3-flash:cloud",
                "provider": "ollama-launch",
                "error": None,
            }

    monkeypatch.setattr("apps.inference.services.HermesClient", lambda: FakeHermes())
    monkeypatch.setattr(
        "apps.inference.services.ollama_status",
        lambda model: {
            "reachable": True,
            "version": "0.40.22",
            "local_model": False,
            "served": True,
            "tool_calling": True,
            "model_kind": "ollama-hosted",
            "error": None,
        },
    )

    response = auth_client.get("/api/v1/inference/status/")
    assert response.status_code == 200
    data = response.data
    assert data["hermes"]["version"] == "1.0.3"
    assert data["hermes"]["model"] == "glm-5.3-flash:cloud"
    assert data["ollama"]["model_kind"] == "ollama-hosted"
    assert data["ollama"]["tool_calling"] is True
    assert data["chat"]["ready"] is True
    assert "key" not in json.dumps(data).lower()


def test_inference_model_requires_auth(api_client):
    assert api_client.get("/api/v1/inference/model/").status_code == 403
    assert api_client.put("/api/v1/inference/model/", {}, format="json").status_code == 403


def test_inference_model_get_lists_provider_models(auth_client, settings, tmp_path):
    settings.DNALINUX_HERMES_CONFIG_PATH = _write_config(tmp_path)
    response = auth_client.get("/api/v1/inference/model/")
    assert response.status_code == 200
    assert response.data == {
        "provider": "ollama-launch",
        "current": "glm-5.3-flash:cloud",
        "models": [
            "deepseek-v4.1-flash:1017-cloud",
            "glm-5.3-flash:cloud",
        ],
        "can_change": True,
        "reason": None,
    }
    assert "secret-value" not in json.dumps(response.data)


def test_inference_model_get_reports_unavailable_config(auth_client, settings, tmp_path):
    settings.DNALINUX_HERMES_CONFIG_PATH = tmp_path / "missing.yaml"
    response = auth_client.get("/api/v1/inference/model/")
    assert response.status_code == 200
    assert response.data["can_change"] is False
    assert response.data["models"] == []
    assert response.data["reason"]


def test_change_model_updates_config_and_restarts(
    auth_client, settings, tmp_path, monkeypatch
):
    path = _write_config(tmp_path)
    settings.DNALINUX_HERMES_CONFIG_PATH = path
    settings.DNALINUX_HERMES_MODEL_CHANGE_TIMEOUT = 0.05
    restarted = []
    target = {"model": "deepseek-v4.1-flash:1017-cloud"}
    monkeypatch.setattr("apps.inference.services.ollama_status", _fake_ollama)
    monkeypatch.setattr("apps.inference.services.restart_hermes_gateway", lambda: restarted.append(True))
    monkeypatch.setattr("apps.inference.services.HermesClient", _fake_hermes(target))

    response = auth_client.put(
        "/api/v1/inference/model/",
        {"model": "deepseek-v4.1-flash:1017-cloud"},
        format="json",
    )
    assert response.status_code == 200, response.data
    assert response.data["current"] == "deepseek-v4.1-flash:1017-cloud"
    assert response.data["changed"] is True
    assert restarted == [True]

    saved = yaml.safe_load(path.read_text())
    assert saved["model"]["default"] == "deepseek-v4.1-flash:1017-cloud"
    assert saved["providers"]["ollama-launch"]["default_model"] == "deepseek-v4.1-flash:1017-cloud"
    assert saved["model"]["api_key"] == "secret-value"
    assert saved["skills"]["external_dirs"] == ["/home/ubuntu/tonina/skills/hermes"]
    backup = path.with_name(path.name + ".bak")
    assert "glm-5.3-flash:cloud" in backup.read_text()


def test_change_model_rejects_unconfigured_or_toolless(
    auth_client, settings, tmp_path, monkeypatch
):
    settings.DNALINUX_HERMES_CONFIG_PATH = _write_config(tmp_path)
    monkeypatch.setattr("apps.inference.services.ollama_status", _fake_ollama)
    monkeypatch.setattr("apps.inference.services.restart_hermes_gateway", lambda: None)

    response = auth_client.put(
        "/api/v1/inference/model/", {"model": "not-a-model"}, format="json"
    )
    assert response.status_code == 400
    assert response.data["error"]["code"] == "invalid_model"

    monkeypatch.setattr(
        "apps.inference.services.ollama_status",
        lambda model: {**_fake_ollama(model), "served": True, "tool_calling": False},
    )
    response = auth_client.put(
        "/api/v1/inference/model/",
        {"model": "deepseek-v4.1-flash:1017-cloud"},
        format="json",
    )
    assert response.status_code == 400
    assert response.data["error"]["code"] == "model_no_tools"


def test_change_model_rejects_while_chat_turn_running(
    auth_client, workspace, settings, tmp_path, monkeypatch
):
    settings.DNALINUX_HERMES_CONFIG_PATH = _write_config(tmp_path)
    conversation = Conversation.objects.create(workspace=workspace, title="Chat")
    AgentRun.objects.create(
        conversation=conversation,
        hermes_session_id="session",
        model="glm-5.3-flash:cloud",
        status=AgentRun.Status.RUNNING,
    )
    response = auth_client.put(
        "/api/v1/inference/model/",
        {"model": "deepseek-v4.1-flash:1017-cloud"},
        format="json",
    )
    assert response.status_code == 409
    assert response.data["error"]["code"] == "chat_busy"


def test_change_model_restores_config_when_restart_fails(
    auth_client, settings, tmp_path, monkeypatch
):
    path = _write_config(tmp_path)
    original = path.read_text()
    settings.DNALINUX_HERMES_CONFIG_PATH = path
    calls = []

    def fail():
        calls.append(True)
        raise ModelConfigurationError("restart_failed", "boom", status_code=502)

    monkeypatch.setattr("apps.inference.services.ollama_status", _fake_ollama)
    monkeypatch.setattr("apps.inference.services.restart_hermes_gateway", fail)

    response = auth_client.put(
        "/api/v1/inference/model/",
        {"model": "deepseek-v4.1-flash:1017-cloud"},
        format="json",
    )
    assert response.status_code == 502
    assert response.data["error"]["code"] == "restart_failed"
    assert path.read_text() == original
    assert len(calls) >= 1


def test_change_model_same_model_is_noop(
    auth_client, settings, tmp_path, monkeypatch
):
    settings.DNALINUX_HERMES_CONFIG_PATH = _write_config(tmp_path)
    restarted = []
    monkeypatch.setattr(
        "apps.inference.services.restart_hermes_gateway",
        lambda: restarted.append(True),
    )
    response = auth_client.put(
        "/api/v1/inference/model/",
        {"model": "glm-5.3-flash:cloud"},
        format="json",
    )
    assert response.status_code == 200
    assert response.data["changed"] is False
    assert restarted == []
