import errno

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.workspaces.services import create_workspace
from services import paths as path_services

pytestmark = pytest.mark.django_db


@pytest.fixture
def s3_mounted(monkeypatch, settings, workspace, workspace_root):
    settings.DNALINUX_S3_ENABLED = True
    settings.DNALINUX_S3_BUCKET = "bucket"
    state = {"mounted": True}

    def is_mounted(ws):
        return state["mounted"] and ws.pk == workspace.pk

    monkeypatch.setattr(path_services, "is_s3_mounted", is_mounted)
    mount_dir = path_services.s3_mount_path(workspace)
    mount_dir.mkdir(exist_ok=True)
    return {"mount_dir": mount_dir, "state": state}


def upload(client, workspace, name, content=b"data", path="s3"):
    return client.post(
        f"/api/v1/workspaces/{workspace.id}/files/upload/",
        {"file": SimpleUploadedFile(name, content), "path": path},
        format="multipart",
    )


def test_listing_and_badge_source_for_s3(auth_client, workspace, s3_mounted):
    (s3_mounted["mount_dir"] / "remote.txt").write_text("from bucket")
    response = auth_client.get(f"/api/v1/workspaces/{workspace.id}/files/")
    assert response.status_code == 200
    s3_entry = next(e for e in response.data["entries"] if e["name"] == "s3")
    assert s3_entry["kind"] == "dir"
    assert s3_entry["source"] == "s3"

    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/", {"path": "s3"}
    )
    assert response.status_code == 200
    entry = next(e for e in response.data["entries"] if e["name"] == "remote.txt")
    assert entry["source"] == "s3"
    assert entry["file_id"]


def test_full_file_management_under_s3(auth_client, workspace, s3_mounted):
    response = upload(auth_client, workspace, "sample.txt", b"hello s3")
    assert response.status_code == 201, response.data
    file_id = response.data["file_id"]
    path = response.data["path"]
    assert path == "s3/sample.txt"
    assert (s3_mounted["mount_dir"] / "sample.txt").read_bytes() == b"hello s3"

    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/{file_id}/content/"
    )
    assert response.status_code == 200
    assert response.data["content"] == "hello s3"

    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/{file_id}/download/"
    )
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == b"hello s3"

    response = auth_client.post(
        f"/api/v1/workspaces/{workspace.id}/files/mkdir/",
        {"path": "s3/folder"},
        format="json",
    )
    assert response.status_code == 201
    assert (s3_mounted["mount_dir"] / "folder").is_dir()

    response = auth_client.patch(
        f"/api/v1/workspaces/{workspace.id}/files/{file_id}/",
        {"name": "renamed.txt"},
        format="json",
    )
    assert response.status_code == 200
    assert response.data["path"] == "s3/renamed.txt"
    assert (s3_mounted["mount_dir"] / "renamed.txt").is_file()

    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/download-dir/", {"path": "s3"}
    )
    assert response.status_code == 200
    assert b"".join(response.streaming_content)

    response = auth_client.delete(
        f"/api/v1/workspaces/{workspace.id}/files/{file_id}/"
    )
    assert response.status_code == 204
    assert not (s3_mounted["mount_dir"] / "renamed.txt").exists()


def test_s3_is_hidden_and_rejected_when_unmounted(
    auth_client, workspace, s3_mounted
):
    uploaded = upload(auth_client, workspace, "remote.txt", b"from bucket").data
    s3_mounted["state"]["mounted"] = False

    response = auth_client.get(f"/api/v1/workspaces/{workspace.id}/files/")
    assert response.status_code == 200
    assert all(e["name"] != "s3" for e in response.data["entries"])

    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/", {"path": "s3"}
    )
    assert response.status_code == 503
    assert response.data["error"]["code"] == "storage_unavailable"

    response = upload(auth_client, workspace, "new.txt")
    assert response.status_code == 503
    assert not (s3_mounted["mount_dir"] / "new.txt").exists()

    for suffix in ("content/", "download/"):
        response = auth_client.get(
            f"/api/v1/workspaces/{workspace.id}/files/{uploaded['file_id']}/{suffix}"
        )
        assert response.status_code == 503

    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/download-dir/", {"path": "s3"}
    )
    assert response.status_code == 503

    response = auth_client.post(
        f"/api/v1/workspaces/{workspace.id}/files/delete-dir/",
        {"path": "s3"},
        format="json",
    )
    assert response.status_code == 503


def test_mount_point_cannot_be_deleted_or_renamed(auth_client, workspace, s3_mounted):
    response = auth_client.post(
        f"/api/v1/workspaces/{workspace.id}/files/delete-dir/",
        {"path": "s3"},
        format="json",
    )
    assert response.status_code == 400
    assert response.data["error"]["code"] == "invalid_path"

    upload(auth_client, workspace, "a.txt", path="data")
    response = auth_client.get(f"/api/v1/workspaces/{workspace.id}/files/", {"path": "data"})
    entry = next(e for e in response.data["entries"] if e["name"] == "a.txt")
    response = auth_client.patch(
        f"/api/v1/workspaces/{workspace.id}/files/{entry['file_id']}/",
        {"path": "s3"},
        format="json",
    )
    assert response.status_code == 400


def test_search_skips_s3(auth_client, workspace, s3_mounted, workspace_root):
    (s3_mounted["mount_dir"] / "match_s3.txt").write_text("s3")
    data = workspace_root / workspace.directory_name / "data"
    (data / "match_local.txt").write_text("local")
    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/search/", {"q": "match"}
    )
    assert response.status_code == 200
    names = [entry["name"] for entry in response.data]
    assert names == ["match_local.txt"]


def test_cross_store_rename_uses_copy_fallback(
    auth_client, workspace, s3_mounted, monkeypatch
):
    from services import storage as storage_module

    uploaded = upload(auth_client, workspace, "a.txt", b"cross", path="data").data
    real_rename = storage_module.os.rename

    def fake_rename(source, target):
        raise OSError(errno.EXDEV, "Cross-device link")

    monkeypatch.setattr(storage_module.os, "rename", fake_rename)
    response = auth_client.patch(
        f"/api/v1/workspaces/{workspace.id}/files/{uploaded['file_id']}/",
        {"path": "s3/moved.txt"},
        format="json",
    )
    assert response.status_code == 200, response.data
    assert response.data["path"] == "s3/moved.txt"
    assert (s3_mounted["mount_dir"] / "moved.txt").read_bytes() == b"cross"
    assert not (
        path_services.workspace_root(workspace) / "data" / "a.txt"
    ).exists()
    monkeypatch.setattr(storage_module.os, "rename", real_rename)


def test_delete_workspace_cleans_marker_after_unmount_race(
    auth_client, workspace, settings, workspace_root, monkeypatch
):
    import time

    settings.DNALINUX_S3_ENABLED = True
    settings.DNALINUX_S3_BUCKET = "bucket"
    mount_dir = path_services.s3_mount_path(workspace)
    mount_dir.mkdir(exist_ok=True)
    started = time.monotonic()
    mounted = {"value": True}
    calls = {"n": 0}

    def is_mounted(ws):
        # The mount manager finishes releasing the mount after the deletion
        # lock has been released.
        if time.monotonic() - started > 0.3:
            mounted["value"] = False
        return mounted["value"] and ws.pk == workspace.pk

    def fake_unmount(ws, *, lazy=False):
        calls["n"] += 1
        # Simulate the web service's NoNewPrivileges inability to unmount.
        raise OSError("Could not unmount the S3 workspace mount.")

    monkeypatch.setattr(path_services, "is_s3_mounted", is_mounted)
    monkeypatch.setattr(path_services, "unmount_s3_mount", fake_unmount)

    response = auth_client.delete(f"/api/v1/workspaces/{workspace.id}/")
    assert response.status_code == 204
    assert calls["n"] == 1
    assert not mount_dir.exists()
    assert not path_services.s3_stop_marker_path(workspace).exists()


def test_delete_workspace_unmounts_and_preserves_bucket_objects(
    auth_client, workspace, settings, workspace_root, monkeypatch
):
    settings.DNALINUX_S3_ENABLED = True
    settings.DNALINUX_S3_BUCKET = "bucket"
    events = []
    mounted = {"value": True}
    mount_dir = path_services.s3_mount_path(workspace)
    (mount_dir / "object.txt").write_text("in bucket")

    def is_mounted(ws):
        return mounted["value"] and ws.pk == workspace.pk

    def fake_unmount(ws, *, lazy=False):
        marker = path_services.s3_stop_marker_path(ws)
        events.append(("unmount", marker.exists(), lazy))
        mounted["value"] = False

    monkeypatch.setattr(path_services, "is_s3_mounted", is_mounted)
    monkeypatch.setattr(path_services, "unmount_s3_mount", fake_unmount)

    response = auth_client.delete(f"/api/v1/workspaces/{workspace.id}/")
    assert response.status_code == 204
    assert events == [("unmount", True, False)]
    assert not mount_dir.exists()
    assert not path_services.s3_stop_marker_path(workspace).exists()
