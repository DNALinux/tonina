import pytest

pytestmark = pytest.mark.django_db


def test_health_is_public(api_client):
    response = api_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_status_requires_authentication(api_client):
    assert api_client.get("/api/v1/system/status/").status_code == 403


def test_status_reports_diagnostics(auth_client, workspace):
    response = auth_client.get("/api/v1/system/status/")
    assert response.status_code == 200
    data = response.data
    assert data["app_version"]
    assert data["django_version"]
    assert data["database"]["engine"] == "sqlite"
    assert data["database"]["journal_mode"]
    assert isinstance(data["database"]["size_bytes"], int)
    assert data["workspaces"] == 1
    assert data["files"] == {"present": 0, "missing": 0}
    assert "workspace_root" not in data  # host paths are never exposed
