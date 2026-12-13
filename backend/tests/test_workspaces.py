import pytest

from apps.workspaces.models import Workspace

pytestmark = pytest.mark.django_db


def test_create_workspace_creates_layout(auth_client, workspace_root):
    response = auth_client.post("/api/v1/workspaces/", {"name": "Genome Project"})
    assert response.status_code == 201
    data = response.data
    assert data["name"] == "Genome Project"
    assert data["is_default"] is True
    assert data["settings"]["memory_gb"] == 4
    assert data["file_count"] == 0

    workspace = Workspace.objects.get(pk=data["id"])
    root = workspace_root / workspace.directory_name
    for subdir in ("data", "references", "results", "scripts", "runs"):
        assert (root / subdir).is_dir()


def test_second_workspace_is_not_default_and_can_become_default(auth_client, user):
    first = auth_client.post("/api/v1/workspaces/", {"name": "First"}).data
    second = auth_client.post("/api/v1/workspaces/", {"name": "Second"}).data
    assert first["is_default"] is True
    assert second["is_default"] is False

    response = auth_client.patch(
        f"/api/v1/workspaces/{second['id']}/", {"is_default": True}, format="json"
    )
    assert response.status_code == 200
    assert response.data["is_default"] is True
    assert Workspace.objects.get(pk=first["id"]).is_default is False
    assert Workspace.objects.filter(owner=user, is_default=True).count() == 1


def test_workspace_isolation(auth_client, other_client, workspace):
    assert auth_client.get(f"/api/v1/workspaces/{workspace.id}/").status_code == 200
    assert other_client.get(f"/api/v1/workspaces/{workspace.id}/").status_code == 404
    assert (
        other_client.get(f"/api/v1/workspaces/{workspace.id}/files/").status_code == 404
    )


def test_settings_patch_merges(auth_client, workspace):
    response = auth_client.patch(
        f"/api/v1/workspaces/{workspace.id}/settings/",
        {"memory_gb": 8, "agent_instructions": "Prefer conservative parameters."},
        format="json",
    )
    assert response.status_code == 200
    settings = response.data
    assert settings["memory_gb"] == 8
    assert settings["agent_instructions"] == "Prefer conservative parameters."
    assert settings["cpu"] == 2  # untouched default
    assert settings["wall_time_seconds"] == 3600


def test_settings_rejects_invalid_values(auth_client, workspace):
    response = auth_client.patch(
        f"/api/v1/workspaces/{workspace.id}/settings/",
        {"memory_gb": -1},
        format="json",
    )
    assert response.status_code == 400


def test_delete_workspace_removes_directory(auth_client, workspace, workspace_root):
    root = workspace_root / workspace.directory_name
    assert root.exists()
    response = auth_client.delete(f"/api/v1/workspaces/{workspace.id}/")
    assert response.status_code == 204
    assert not root.exists()
    assert not Workspace.objects.filter(pk=workspace.id).exists()


def test_delete_default_promotes_another(auth_client, user):
    first = auth_client.post("/api/v1/workspaces/", {"name": "First"}).data
    second = auth_client.post("/api/v1/workspaces/", {"name": "Second"}).data
    auth_client.delete(f"/api/v1/workspaces/{first['id']}/")
    assert Workspace.objects.get(pk=second["id"]).is_default is True


def test_blank_name_rejected(auth_client):
    response = auth_client.post("/api/v1/workspaces/", {"name": "   "})
    assert response.status_code == 400
