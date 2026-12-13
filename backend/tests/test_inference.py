import json

import pytest

pytestmark = pytest.mark.django_db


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
