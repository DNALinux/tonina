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


def _write_config_with_anthropic(tmp_path, *, current="glm-5.3-flash:cloud", current_provider="ollama-launch"):
    path = tmp_path / "config.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "_config_version": 58,
                "model": {
                    "api_key": "secret-value" if current_provider == "ollama-launch" else "sk-ant-test",
                    "base_url": "http://127.0.0.1:11434/v1" if current_provider == "ollama-launch" else "https://api.anthropic.com",
                    "default": current,
                    "provider": current_provider,
                },
                "providers": {
                    "ollama-launch": {
                        "api": "http://127.0.0.1:11434/v1",
                        "default_model": "glm-5.3-flash:cloud",
                        "models": [
                            "glm-5.3-flash:cloud",
                            "deepseek-v4.1-flash:1017-cloud",
                        ],
                        "name": "Ollama",
                    },
                    "anthropic": {
                        "api": "https://api.anthropic.com",
                        "default_model": "claude-sonnet-4-20250514",
                        "models": [
                            "claude-sonnet-4-20250514",
                            "claude-opus-4-20250514",
                            "claude-haiku-4-5-20251001",
                        ],
                        "name": "Anthropic",
                    },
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


def _fake_hermes_anthropic(model_ref):
    class FakeHermes:
        def status(self):
            return {
                "configured": True,
                "reachable": True,
                "version": "1.0.3",
                "model_alias": "hermes-agent",
                "model": model_ref["model"],
                "provider": "anthropic",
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
    assert api_client.post("/api/v1/inference/model/refresh/").status_code == 403


def test_inference_model_get_lists_provider_models(auth_client, settings, tmp_path):
    settings.DNALINUX_HERMES_CONFIG_PATH = _write_config(tmp_path)
    response = auth_client.get("/api/v1/inference/model/")
    assert response.status_code == 200
    assert response.data["provider"] == "ollama-launch"
    assert response.data["current"] == "glm-5.3-flash:cloud"
    assert response.data["models"] == [
        "deepseek-v4.1-flash:1017-cloud",
        "glm-5.3-flash:cloud",
    ]
    assert response.data["can_change"] is True
    assert response.data["reason"] is None
    # New fields are additive - check they exist
    assert "providers" in response.data
    assert "anthropic_key_configured" in response.data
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


# --- Anthropic provider tests ---


def test_inference_model_get_lists_all_providers_and_key_flag(auth_client, settings, tmp_path):
    settings.DNALINUX_HERMES_CONFIG_PATH = _write_config_with_anthropic(tmp_path)
    settings.DNALINUX_ENV_PATH = tmp_path / ".env"
    # No key configured yet
    response = auth_client.get("/api/v1/inference/model/")
    assert response.status_code == 200
    assert "providers" in response.data
    assert "ollama-launch" in response.data["providers"]
    assert "anthropic" in response.data["providers"]
    assert response.data["providers"]["anthropic"]["name"] == "Anthropic"
    assert "claude-sonnet-4-20250514" in response.data["providers"]["anthropic"]["models"]
    assert response.data["anthropic_key_configured"] is False

    # Write key to env and check flag flips
    (tmp_path / ".env").write_text("DNALINUX_ANTHROPIC_API_KEY=sk-ant-test123\n", encoding="utf-8")
    response = auth_client.get("/api/v1/inference/model/")
    assert response.data["anthropic_key_configured"] is True
    assert "sk-ant-test123" not in json.dumps(response.data)


def test_change_model_to_anthropic_saves_key_to_env_and_updates_config(
    auth_client, settings, tmp_path, monkeypatch
):
    path = _write_config_with_anthropic(tmp_path)
    env_path = tmp_path / ".env"
    settings.DNALINUX_HERMES_CONFIG_PATH = path
    settings.DNALINUX_ENV_PATH = env_path
    settings.DNALINUX_HERMES_MODEL_CHANGE_TIMEOUT = 0.05

    target = {"model": "claude-sonnet-4-20250514"}
    monkeypatch.setattr("apps.inference.services.restart_hermes_gateway", lambda: None)
    monkeypatch.setattr("apps.inference.services.fetch_anthropic_models", lambda key=None, **kw: ["claude-sonnet-4-20250514", "claude-haiku-4-5-20251001"])
    monkeypatch.setattr("apps.inference.services.HermesClient", _fake_hermes_anthropic(target))
    # Should NOT call ollama_status for anthropic
    called_ollama = []
    monkeypatch.setattr(
        "apps.inference.services.ollama_status",
        lambda model: (called_ollama.append(model), _fake_ollama(model))[1],
    )

    response = auth_client.put(
        "/api/v1/inference/model/",
        {"model": "claude-sonnet-4-20250514", "provider": "anthropic", "api_key": "sk-ant-test-key-123"},
        format="json",
    )
    assert response.status_code == 200, response.data
    assert response.data["current"] == "claude-sonnet-4-20250514"
    assert response.data["provider"] == "anthropic"
    assert response.data["changed"] is True
    assert called_ollama == []

    # Env file contains key
    assert env_path.exists()
    assert "DNALINUX_ANTHROPIC_API_KEY=sk-ant-test-key-123" in env_path.read_text()
    assert "sk-ant-test-key-123" not in json.dumps(response.data)

    # Hermes config updated
    saved = yaml.safe_load(path.read_text())
    assert saved["model"]["provider"] == "anthropic"
    assert saved["model"]["default"] == "claude-sonnet-4-20250514"
    assert saved["providers"]["anthropic"]["default_model"] == "claude-sonnet-4-20250514"
    assert saved["providers"]["anthropic"]["api_key"] == "sk-ant-test-key-123"
    assert saved["model"]["api_key"] == "sk-ant-test-key-123"
    assert saved["model"]["base_url"] == "https://api.anthropic.com"


def test_change_model_same_anthropic_with_new_key_updates_provider_config(
    auth_client, settings, tmp_path, monkeypatch
):
    path = _write_config_with_anthropic(
        tmp_path,
        current="claude-sonnet-4-20250514",
        current_provider="anthropic",
    )
    env_path = tmp_path / ".env"
    settings.DNALINUX_HERMES_CONFIG_PATH = path
    settings.DNALINUX_ENV_PATH = env_path
    settings.DNALINUX_HERMES_MODEL_CHANGE_TIMEOUT = 0.05
    restarted = []
    monkeypatch.setattr(
        "apps.inference.services.restart_hermes_gateway",
        lambda: restarted.append(True),
    )
    target = {"model": "claude-sonnet-4-20250514"}
    monkeypatch.setattr(
        "apps.inference.services.HermesClient", _fake_hermes_anthropic(target)
    )
    monkeypatch.setattr(
        "apps.inference.services.fetch_anthropic_models",
        lambda key=None, **kw: ["claude-sonnet-4-20250514", "claude-new-model"],
    )
    response = auth_client.put(
        "/api/v1/inference/model/",
        {
            "model": "claude-sonnet-4-20250514",
            "provider": "anthropic",
            "api_key": "sk-ant-updated-key",
        },
        format="json",
    )
    assert response.status_code == 200, response.data
    assert response.data["changed"] is True
    assert restarted == [True]
    saved = yaml.safe_load(path.read_text())
    assert saved["providers"]["anthropic"]["api_key"] == "sk-ant-updated-key"
    assert saved["model"]["api_key"] == "sk-ant-updated-key"


def test_change_model_to_anthropic_rejects_without_key(auth_client, settings, tmp_path, monkeypatch):
    path = _write_config_with_anthropic(tmp_path)
    settings.DNALINUX_HERMES_CONFIG_PATH = path
    settings.DNALINUX_ENV_PATH = tmp_path / ".env"
    monkeypatch.setattr("apps.inference.services.restart_hermes_gateway", lambda: None)

    response = auth_client.put(
        "/api/v1/inference/model/",
        {"model": "claude-sonnet-4-20250514", "provider": "anthropic"},
        format="json",
    )
    assert response.status_code == 400
    assert response.data["error"]["code"] == "missing_api_key"


def test_switch_back_to_ollama_keeps_anthropic_key_in_env(
    auth_client, settings, tmp_path, monkeypatch
):
    path = _write_config_with_anthropic(tmp_path, current="claude-sonnet-4-20250514", current_provider="anthropic")
    env_path = tmp_path / ".env"
    env_path.write_text("DNALINUX_ANTHROPIC_API_KEY=sk-ant-keep-me\n", encoding="utf-8")
    settings.DNALINUX_HERMES_CONFIG_PATH = path
    settings.DNALINUX_ENV_PATH = env_path
    settings.DNALINUX_HERMES_MODEL_CHANGE_TIMEOUT = 0.05

    target = {"model": "glm-5.3-flash:cloud"}
    monkeypatch.setattr("apps.inference.services.ollama_status", _fake_ollama)
    monkeypatch.setattr("apps.inference.services.restart_hermes_gateway", lambda: None)
    monkeypatch.setattr("apps.inference.services.HermesClient", _fake_hermes(target))

    response = auth_client.put(
        "/api/v1/inference/model/",
        {"model": "glm-5.3-flash:cloud", "provider": "ollama-launch"},
        format="json",
    )
    assert response.status_code == 200, response.data
    assert response.data["provider"] == "ollama-launch"
    assert response.data["current"] == "glm-5.3-flash:cloud"

    # Anthropic key still in env
    assert "DNALINUX_ANTHROPIC_API_KEY=sk-ant-keep-me" in env_path.read_text()

    saved = yaml.safe_load(path.read_text())
    assert saved["model"]["provider"] == "ollama-launch"


def test_change_model_anthropic_infers_provider_without_explicit_provider(
    auth_client, settings, tmp_path, monkeypatch
):
    path = _write_config_with_anthropic(tmp_path)
    env_path = tmp_path / ".env"
    env_path.write_text("DNALINUX_ANTHROPIC_API_KEY=sk-ant-infer\n", encoding="utf-8")
    settings.DNALINUX_HERMES_CONFIG_PATH = path
    settings.DNALINUX_ENV_PATH = env_path
    settings.DNALINUX_HERMES_MODEL_CHANGE_TIMEOUT = 0.05

    target = {"model": "claude-opus-4-20250514"}
    monkeypatch.setattr("apps.inference.services.restart_hermes_gateway", lambda: None)
    monkeypatch.setattr("apps.inference.services.fetch_anthropic_models", lambda key=None, **kw: ["claude-opus-4-20250514", "claude-haiku-4-5-20251001"])
    monkeypatch.setattr("apps.inference.services.HermesClient", _fake_hermes_anthropic(target))

    # No provider field - should infer anthropic
    response = auth_client.put(
        "/api/v1/inference/model/",
        {"model": "claude-opus-4-20250514"},
        format="json",
    )
    assert response.status_code == 200, response.data
    assert response.data["provider"] == "anthropic"


def test_refresh_anthropic_models_endpoint_updates_config(
    auth_client, settings, tmp_path, monkeypatch
):
    path = _write_config_with_anthropic(tmp_path)
    env_path = tmp_path / ".env"
    env_path.write_text("DNALINUX_ANTHROPIC_API_KEY=sk-ant-refresh\n", encoding="utf-8")
    settings.DNALINUX_HERMES_CONFIG_PATH = path
    settings.DNALINUX_ENV_PATH = env_path
    monkeypatch.setattr(
        "apps.inference.services.fetch_anthropic_models",
        lambda key=None, **kw: ["claude-sonnet-5-6", "claude-haiku-5-5"],
    )
    response = auth_client.post("/api/v1/inference/model/refresh/")
    assert response.status_code == 200, response.data
    assert response.data["providers"]["anthropic"]["models"] == [
        "claude-haiku-5-5",
        "claude-sonnet-5-6",
    ]
    saved = yaml.safe_load(path.read_text())
    assert saved["providers"]["anthropic"]["models"] == [
        "claude-sonnet-5-6",
        "claude-haiku-5-5",
    ]


def test_refresh_anthropic_models_reports_error(
    auth_client, settings, tmp_path, monkeypatch
):
    path = _write_config_with_anthropic(tmp_path)
    env_path = tmp_path / ".env"
    env_path.write_text("DNALINUX_ANTHROPIC_API_KEY=sk-ant-bad\n", encoding="utf-8")
    settings.DNALINUX_HERMES_CONFIG_PATH = path
    settings.DNALINUX_ENV_PATH = env_path

    def fail(key=None, **kw):
        raise ModelConfigurationError(
            "anthropic_auth_failed",
            "Anthropic rejected the API key while listing models (HTTP 401).",
            status_code=400,
        )

    monkeypatch.setattr("apps.inference.services.fetch_anthropic_models", fail)
    response = auth_client.post("/api/v1/inference/model/refresh/")
    assert response.status_code == 400
    assert response.data["error"]["code"] == "anthropic_auth_failed"


def test_fetch_anthropic_models_paginates_and_skips_retired(monkeypatch):
    from apps.inference import services

    calls = []

    class Response:
        def __init__(self, payload, status_code=200):
            self._payload = payload
            self.status_code = status_code

        def json(self):
            return self._payload

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None, params=None):
            calls.append((url, headers, params))
            if params.get("after_id") is None:
                return Response(
                    {
                        "data": [
                            {"id": "claude-sonnet-5-6", "lifecycle": "active"},
                            {"id": "claude-retired", "lifecycle": "retired"},
                        ],
                        "has_more": True,
                        "last_id": "claude-retired",
                    }
                )
            return Response(
                {
                    "data": [
                        {"id": "claude-haiku-5-5", "lifecycle": "active"},
                        {"id": "claude-sonnet-5-6", "lifecycle": "active"},
                    ],
                    "has_more": False,
                    "last_id": "claude-haiku-5-5",
                }
            )

    monkeypatch.setattr(services.httpx, "Client", Client)
    models = services.fetch_anthropic_models("sk-ant-test")
    assert models == ["claude-sonnet-5-6", "claude-haiku-5-5"]
    assert len(calls) == 2
    assert calls[0][1]["x-api-key"] == "sk-ant-test"
    assert calls[0][1]["anthropic-version"] == "2023-06-01"
    assert calls[1][2]["after_id"] == "claude-retired"
