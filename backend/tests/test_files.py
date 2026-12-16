import base64
import io
import os
import zipfile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.files.models import WorkspaceFile
from apps.workspaces.services import create_workspace
from services.errors import InvalidPath
from services.paths import resolve_workspace_path, workspace_root

pytestmark = pytest.mark.django_db


def upload(client, workspace, name="sample.txt", content=b"hello world", path="data"):
    return client.post(
        f"/api/v1/workspaces/{workspace.id}/files/upload/",
        {"file": SimpleUploadedFile(name, content), "path": path},
        format="multipart",
    )


def test_upload_creates_identity(auth_client, workspace, workspace_root):
    response = upload(auth_client, workspace)
    assert response.status_code == 201
    data = response.data
    assert data["name"] == "sample.txt"
    assert data["path"] == "data/sample.txt"
    assert data["canonical_path"] == "/workspace/data/sample.txt"
    assert data["lifecycle"] == "present"

    obj = WorkspaceFile.objects.get(pk=data["file_id"])
    assert obj.workspace == workspace
    host = workspace_root / workspace.directory_name / "data" / "sample.txt"
    assert host.read_bytes() == b"hello world"


def test_duplicate_upload_gets_suffix(auth_client, workspace):
    first = upload(auth_client, workspace).data
    second = upload(auth_client, workspace).data
    assert first["name"] == "sample.txt"
    assert second["name"] == "sample (1).txt"
    assert first["file_id"] != second["file_id"]


def test_listing_registers_external_files_and_marks_missing(auth_client, workspace):
    root = workspace_root(workspace)
    (root / "data" / "external.txt").write_text("outside the API")

    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/", {"path": "data"}
    )
    assert response.status_code == 200
    entries = response.data["entries"]
    external = next(e for e in entries if e["name"] == "external.txt")
    assert external["file_id"]
    obj = WorkspaceFile.objects.get(pk=external["file_id"])
    assert obj.lifecycle == "present"

    (root / "data" / "external.txt").unlink()
    auth_client.get(f"/api/v1/workspaces/{workspace.id}/files/", {"path": "data"})
    obj.refresh_from_db()
    assert obj.lifecycle == "missing"


def test_external_rename_marks_old_missing_and_creates_new_identity(
    auth_client, workspace, workspace_root
):
    original = upload(auth_client, workspace).data
    root = workspace_root / workspace.directory_name
    os.rename(root / "data" / "sample.txt", root / "data" / "moved.txt")

    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/", {"path": "data"}
    )
    moved = next(entry for entry in response.data["entries"] if entry["name"] == "moved.txt")
    assert moved["file_id"] != original["file_id"]

    old = WorkspaceFile.objects.get(pk=original["file_id"])
    assert old.lifecycle == "missing"
    assert WorkspaceFile.objects.filter(pk=moved["file_id"]).exists()


def test_rename_preserves_file_id(auth_client, workspace):
    data = upload(auth_client, workspace).data
    response = auth_client.patch(
        f"/api/v1/workspaces/{workspace.id}/files/{data['file_id']}/",
        {"name": "renamed.txt"},
        format="json",
    )
    assert response.status_code == 200
    assert response.data["file_id"] == data["file_id"]
    assert response.data["path"] == "data/renamed.txt"
    assert WorkspaceFile.objects.filter(pk=data["file_id"]).exists()


def test_rename_conflict(auth_client, workspace):
    upload(auth_client, workspace, name="a.txt")
    second = upload(auth_client, workspace, name="b.txt").data
    response = auth_client.patch(
        f"/api/v1/workspaces/{workspace.id}/files/{second['file_id']}/",
        {"name": "a.txt"},
        format="json",
    )
    assert response.status_code == 409


def test_delete_file(auth_client, workspace, workspace_root):
    data = upload(auth_client, workspace).data
    response = auth_client.delete(
        f"/api/v1/workspaces/{workspace.id}/files/{data['file_id']}/"
    )
    assert response.status_code == 204
    assert not WorkspaceFile.objects.filter(pk=data["file_id"]).exists()
    assert not (workspace_root / workspace.directory_name / "data" / "sample.txt").exists()


def test_cross_workspace_file_id_rejected(auth_client, workspace, user):
    other = create_workspace(user, "Other")
    uploaded = upload(auth_client, workspace).data
    response = auth_client.get(
        f"/api/v1/workspaces/{other.id}/files/{uploaded['file_id']}/"
    )
    assert response.status_code == 404


def test_path_traversal_rejected(auth_client, workspace):
    response = upload(auth_client, workspace, path="../outside")
    assert response.status_code == 400

    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/", {"path": "../../etc"}
    )
    assert response.status_code == 400


def test_symlink_escape_is_hidden_and_rejected(auth_client, workspace):
    root = workspace_root(workspace)
    (root / "data").mkdir(exist_ok=True)
    os.symlink("/etc", root / "data" / "escape")

    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/", {"path": "data"}
    )
    assert response.status_code == 200
    assert all(entry["name"] != "escape" for entry in response.data["entries"])
    with pytest.raises(InvalidPath):
        resolve_workspace_path(workspace, "data/escape/passwd", must_exist=True)


def test_preview_is_bounded_and_text_only(auth_client, workspace, settings):
    settings.DNALINUX_PREVIEW_BYTES = 5
    data = upload(auth_client, workspace, name="notes.txt", content=b"abcdefghij").data
    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/{data['file_id']}/content/"
    )
    assert response.status_code == 200
    assert response.data["content"] == "abcde"
    assert response.data["truncated"] is True
    assert response.data["size_bytes"] == 10

    binary = upload(auth_client, workspace, name="blob.bin", content=b"\x00\x01\x02").data
    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/{binary['file_id']}/content/"
    )
    assert response.status_code == 415

    fastq = upload(auth_client, workspace, name="reads.fastq", content=b"@read\nACGT\n").data
    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/{fastq['file_id']}/content/"
    )
    assert response.status_code == 415  # no biological previews in the MVP


def test_upload_size_limit(auth_client, workspace, settings):
    settings.DNALINUX_MAX_UPLOAD_BYTES = 4
    response = upload(auth_client, workspace, content=b"too large")
    assert response.status_code == 413
    assert not WorkspaceFile.objects.filter(workspace=workspace).exists()


def test_download(auth_client, workspace):
    data = upload(auth_client, workspace, content=b"download me").data
    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/{data['file_id']}/download/"
    )
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == b"download me"


def test_mkdir_and_delete_dir(auth_client, workspace, workspace_root):
    response = auth_client.post(
        f"/api/v1/workspaces/{workspace.id}/files/mkdir/",
        {"path": "data/newdir"},
        format="json",
    )
    assert response.status_code == 201
    assert (workspace_root / workspace.directory_name / "data" / "newdir").is_dir()

    response = auth_client.post(
        f"/api/v1/workspaces/{workspace.id}/files/delete-dir/",
        {"path": "data/newdir"},
        format="json",
    )
    assert response.status_code == 200
    assert not (workspace_root / workspace.directory_name / "data" / "newdir").exists()


def test_search(auth_client, workspace):
    upload(auth_client, workspace, name="sample_R1.fastq.gz", content=b"@r\nACGT\n")
    upload(auth_client, workspace, name="other.txt", content=b"x")
    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/search/", {"q": "sample"}
    )
    assert response.status_code == 200
    names = [entry["name"] for entry in response.data]
    assert names == ["sample_R1.fastq.gz"]


def download_dir(client, workspace, path):
    return client.get(
        f"/api/v1/workspaces/{workspace.id}/files/download-dir/", {"path": path}
    )


def read_zip(response):
    return zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content)))


def test_download_directory_zip(auth_client, workspace, workspace_root):
    root = workspace_root / workspace.directory_name
    (root / "data" / "nested").mkdir(parents=True, exist_ok=True)
    (root / "data" / "nested" / "nested.txt").write_bytes(b"nested content")
    (root / "data" / ".hidden").write_bytes(b"dot")
    (root / "data" / "empty").mkdir()

    response = download_dir(auth_client, workspace, "data")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/zip"
    assert 'filename="data.zip"' in response["Content-Disposition"]

    archive = read_zip(response)
    names = archive.namelist()
    assert "nested/nested.txt" in names
    assert ".hidden" in names
    assert "empty/" in names
    assert archive.read("nested/nested.txt") == b"nested content"
    assert archive.read(".hidden") == b"dot"


def test_download_directory_skips_escaping_symlinks(
    auth_client, workspace, workspace_root
):
    root = workspace_root / workspace.directory_name
    (root / "data").mkdir(exist_ok=True)
    (root / "data" / "real.txt").write_bytes(b"inside")
    os.symlink("/etc", root / "data" / "escape")
    os.symlink(root / "data" / "real.txt", root / "data" / "inside-link.txt")

    archive = read_zip(download_dir(auth_client, workspace, "data"))
    names = archive.namelist()
    assert all("escape" not in name for name in names)
    assert "inside-link.txt" in names
    assert archive.read("inside-link.txt") == b"inside"


def test_download_directory_empty(auth_client, workspace):
    response = download_dir(auth_client, workspace, "data")
    assert response.status_code == 200
    assert read_zip(response).namelist() == []


def test_download_directory_rejects_bad_paths(auth_client, workspace):
    assert download_dir(auth_client, workspace, "../").status_code == 400
    assert download_dir(auth_client, workspace, "/etc").status_code == 400
    assert download_dir(auth_client, workspace, "missing").status_code == 404

    data = upload(auth_client, workspace, name="sample.txt", content=b"x").data
    assert download_dir(auth_client, workspace, data["path"]).status_code == 400


def test_download_directory_other_user(other_client, workspace):
    response = other_client.get(
        f"/api/v1/workspaces/{workspace.id}/files/download-dir/",
        {"path": "data"},
    )
    assert response.status_code == 404


PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZkXcAAAAASUVORK5CYII="
)
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def image_url(workspace, file_id):
    return f"/api/v1/workspaces/{workspace.id}/files/{file_id}/image/"


def test_image_preview_serves_png_and_jpeg_inline(auth_client, workspace):
    png = upload(auth_client, workspace, name="plot.png", content=PNG_BYTES).data
    response = auth_client.get(image_url(workspace, png["file_id"]))
    assert response.status_code == 200
    assert response["Content-Type"] == "image/png"
    assert "inline" in response["Content-Disposition"]
    assert b"".join(response.streaming_content) == PNG_BYTES

    jpeg = upload(auth_client, workspace, name="plot.jpeg", content=JPEG_BYTES).data
    response = auth_client.get(image_url(workspace, jpeg["file_id"]))
    assert response.status_code == 200
    assert response["Content-Type"] == "image/jpeg"
    assert b"".join(response.streaming_content) == JPEG_BYTES


def test_image_preview_rejects_non_images_and_spoofed_content(auth_client, workspace):
    text = upload(auth_client, workspace, name="notes.txt", content=b"hello").data
    assert auth_client.get(image_url(workspace, text["file_id"])).status_code == 415

    spoofed = upload(auth_client, workspace, name="fake.png", content=b"not a png").data
    assert auth_client.get(image_url(workspace, spoofed["file_id"])).status_code == 415


def test_image_preview_other_user(other_client, workspace, auth_client):
    png = upload(auth_client, workspace, name="plot.png", content=PNG_BYTES).data
    assert other_client.get(image_url(workspace, png["file_id"])).status_code == 404
