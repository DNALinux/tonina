"""File identity and lifecycle services."""
import os

from django.conf import settings
from django.db import IntegrityError
from django.shortcuts import get_object_or_404
from django.utils import timezone

from services.storage import storage
from services.errors import (
    FileConflict,
    InvalidPath,
    PathNotFound,
    UnsupportedPreview,
    UploadTooLarge,
)
from services.paths import (
    canonical_path,
    display_name,
    is_s3_mounted,
    is_s3_path,
    join_relative,
    normalize_relative_path,
    parent_path,
    resolve_workspace_path,
)

from .models import WorkspaceFile

PREVIEW_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".csv",
    ".tsv",
    ".json",
    ".yaml",
    ".yml",
    ".py",
    ".sh",
    ".log",
    ".ini",
    ".toml",
    ".cfg",
    ".conf",
    ".rst",
    ".sql",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".css",
}


def file_for_workspace(workspace, file_id) -> WorkspaceFile:
    return get_object_or_404(WorkspaceFile, pk=file_id, workspace=workspace)


def register_file(workspace, rel_path: str, *, size_bytes: int | None = None) -> WorkspaceFile:
    rel = normalize_relative_path(rel_path, allow_empty=False)
    if size_bytes is None:
        entry = storage.stat(workspace, rel)
        if entry.kind != "file":
            raise InvalidPath("Not a file.")
        size_bytes = entry.size_bytes

    try:
        obj, created = WorkspaceFile.objects.get_or_create(
            workspace=workspace,
            path=rel,
            defaults={
                "size_bytes": size_bytes,
                "lifecycle": WorkspaceFile.Lifecycle.PRESENT,
            },
        )
    except IntegrityError:
        obj = WorkspaceFile.objects.get(workspace=workspace, path=rel)
        created = False

    if not created:
        changed = []
        if obj.size_bytes != size_bytes:
            obj.size_bytes = size_bytes
            changed.append("size_bytes")
        if obj.lifecycle != WorkspaceFile.Lifecycle.PRESENT:
            obj.lifecycle = WorkspaceFile.Lifecycle.PRESENT
            changed.append("lifecycle")
        if changed:
            obj.save(update_fields=[*changed, "updated_at"])
    return obj


def reconcile_missing(workspace, rel_dir: str = "") -> None:
    prefix = f"{rel_dir}/" if rel_dir else ""
    queryset = WorkspaceFile.objects.filter(
        workspace=workspace, lifecycle=WorkspaceFile.Lifecycle.PRESENT
    )
    if prefix:
        queryset = queryset.filter(path__startswith=prefix)
    missing = [
        obj.id
        for obj in queryset.only("id", "path")
        if not (is_s3_path(obj.path) and not is_s3_mounted(workspace))
        and not storage.exists(workspace, obj.path)
    ]
    if missing:
        WorkspaceFile.objects.filter(id__in=missing).update(
            lifecycle=WorkspaceFile.Lifecycle.MISSING, updated_at=timezone.now()
        )


def _file_dict(obj: WorkspaceFile, modified_at=None) -> dict:
    return {
        "file_id": obj.id,
        "path": obj.path,
        "name": display_name(obj.path),
        "kind": "file",
        "size_bytes": obj.size_bytes,
        "lifecycle": obj.lifecycle,
        "canonical_path": canonical_path(obj.path),
        "source": "s3" if is_s3_path(obj.path) else "local",
        "modified_at": modified_at,
    }


def list_directory(workspace, rel_dir: str = "") -> tuple[str, list[dict]]:
    rel = normalize_relative_path(rel_dir, allow_empty=True)
    entries = storage.list_dir(workspace, rel)
    result = []
    for entry in entries:
        if entry.kind == "file":
            obj = register_file(workspace, entry.path, size_bytes=entry.size_bytes)
            result.append(_file_dict(obj, entry.modified_at))
        else:
            result.append(
                {
                    "file_id": None,
                    "path": entry.path,
                    "name": entry.name,
                    "kind": "dir",
                    "size_bytes": 0,
                    "lifecycle": None,
                    "canonical_path": canonical_path(entry.path),
                    "source": entry.source,
                    "modified_at": entry.modified_at,
                }
            )
    reconcile_missing(workspace, rel)
    return rel, result


def create_directory(workspace, rel_path: str) -> str:
    rel = normalize_relative_path(rel_path, allow_empty=False)
    storage.mkdir(workspace, rel)
    return rel


def delete_directory(workspace, rel_path: str) -> str:
    rel = normalize_relative_path(rel_path, allow_empty=False)
    storage.delete_dir(workspace, rel)
    WorkspaceFile.objects.filter(
        workspace=workspace, path__startswith=f"{rel}/"
    ).delete()
    return rel


def sanitize_upload_name(raw) -> str:
    name = str(raw or "").replace("\\", "/").split("/")[-1].strip()
    if not name or name in {".", ".."}:
        raise InvalidPath("Invalid filename.")
    if "\x00" in name or any(ord(ch) < 32 for ch in name):
        raise InvalidPath("Filename contains control characters.")
    if len(name) > 255:
        raise InvalidPath("Filename is too long.")
    return name


def unique_upload_name(workspace, rel_dir: str, name: str) -> str:
    if not storage.exists(workspace, join_relative(rel_dir, name)):
        return name
    root, ext = os.path.splitext(name)
    for index in range(1, 10000):
        candidate = f"{root} ({index}){ext}"
        if not storage.exists(workspace, join_relative(rel_dir, candidate)):
            return candidate
    raise FileConflict("Could not choose a unique filename.")


def upload_file(workspace, rel_dir: str, uploaded, *, max_bytes: int | None = None) -> WorkspaceFile:
    rel_dir = normalize_relative_path(rel_dir, allow_empty=True)
    _, parent = resolve_workspace_path(workspace, rel_dir, allow_empty=True, must_exist=True)
    if not parent.is_dir():
        raise PathNotFound("Upload directory not found.")

    name = unique_upload_name(workspace, rel_dir, sanitize_upload_name(uploaded.name))
    rel = join_relative(rel_dir, name)
    size = storage.write_file(
        workspace,
        rel,
        uploaded.chunks(),
        max_bytes if max_bytes is not None else settings.DNALINUX_MAX_UPLOAD_BYTES,
    )
    try:
        return register_file(workspace, rel, size_bytes=size)
    except Exception:
        try:
            storage.delete_file(workspace, rel)
        except Exception:
            pass
        raise


def write_text_file(
    workspace, rel_path: str, content: str, *, max_bytes: int | None = None
) -> WorkspaceFile:
    """Create or replace a UTF-8 text file in an existing workspace directory."""
    if not isinstance(content, str):
        raise InvalidPath("Text file content must be a string.")
    if "\x00" in content:
        raise InvalidPath("Text file content cannot contain NUL bytes.")
    rel = normalize_relative_path(rel_path, allow_empty=False)
    data = content.encode("utf-8")
    limit = (
        max_bytes if max_bytes is not None else settings.DNALINUX_MAX_TEXT_WRITE_BYTES
    )
    if len(data) > limit:
        raise UploadTooLarge(f"Text file exceeds the {limit}-byte limit.")
    size = storage.write_file(workspace, rel, [data], limit, overwrite=True)
    return register_file(workspace, rel, size_bytes=size)


def rename_file(workspace, file_obj: WorkspaceFile, *, name=None, path=None) -> WorkspaceFile:
    old_rel = file_obj.path
    if name is not None:
        name = sanitize_upload_name(name)
        new_rel = join_relative(parent_path(old_rel), name)
    else:
        new_rel = normalize_relative_path(path, allow_empty=False)

    if new_rel == old_rel:
        return file_obj
    if (
        WorkspaceFile.objects.filter(workspace=workspace, path=new_rel)
        .exclude(pk=file_obj.pk)
        .exists()
    ):
        raise FileConflict("A file already exists at the target path.")

    storage.rename(workspace, old_rel, new_rel)
    try:
        entry = storage.stat(workspace, new_rel)
        file_obj.path = new_rel
        file_obj.size_bytes = entry.size_bytes
        file_obj.lifecycle = WorkspaceFile.Lifecycle.PRESENT
        file_obj.save(update_fields=["path", "size_bytes", "lifecycle", "updated_at"])
    except Exception:
        try:
            storage.rename(workspace, new_rel, old_rel)
        except Exception:
            pass
        raise
    return file_obj


def delete_file(workspace, file_obj: WorkspaceFile) -> None:
    storage.delete_file(workspace, file_obj.path)
    file_obj.delete()


def read_preview(workspace, file_obj: WorkspaceFile, *, max_bytes: int | None = None):
    extension = os.path.splitext(file_obj.path)[1].lower()
    if extension not in PREVIEW_EXTENSIONS:
        raise UnsupportedPreview(
            "This file type is not previewable; download it or open it in the explorer."
        )
    content, truncated, size = storage.read_text(
        workspace,
        file_obj.path,
        max_bytes if max_bytes is not None else settings.DNALINUX_PREVIEW_BYTES,
    )
    return content, truncated, size


def search_files(workspace, query: str, *, limit: int | None = None) -> list[dict]:
    entries = storage.search(
        workspace, query, limit if limit is not None else settings.DNALINUX_SEARCH_LIMIT
    )
    result = []
    for entry in entries:
        obj = register_file(workspace, entry.path, size_bytes=entry.size_bytes)
        result.append(_file_dict(obj, entry.modified_at))
    return result
