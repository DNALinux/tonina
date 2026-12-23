"""Storage provider interface.

Phase 1 ships the local filesystem implementation. A future S3 provider can
implement the same interface without changing the API or the file services.
"""
import errno
import os
import shutil
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings

from . import paths as path_services
from .errors import (
    FileConflict,
    InvalidPath,
    PathNotFound,
    StorageUnavailable,
    UploadTooLarge,
)
from .paths import (
    display_name,
    ensure_workspace_layout,
    normalize_relative_path,
    parent_path,
    resolve_workspace_path,
    workspace_root,
)


@dataclass(frozen=True)
class StorageEntry:
    path: str
    name: str
    kind: str  # "file" | "dir"
    size_bytes: int
    modified_at: datetime | None
    source: str = "local"


def _ensure_s3_available(workspace, rel_path: str) -> None:
    if path_services.is_s3_path(rel_path) and not path_services.is_s3_mounted(workspace):
        raise StorageUnavailable("S3 storage is not mounted for this workspace.")


class StorageProvider(ABC):
    @abstractmethod
    def ensure_layout(self, workspace) -> None: ...

    @abstractmethod
    def list_dir(self, workspace, rel_dir: str) -> list[StorageEntry]: ...

    @abstractmethod
    def stat(self, workspace, rel_path: str) -> StorageEntry: ...

    @abstractmethod
    def exists(self, workspace, rel_path: str) -> bool: ...

    @abstractmethod
    def mkdir(self, workspace, rel_path: str) -> None: ...

    @abstractmethod
    def write_file(
        self, workspace, rel_path: str, chunks, max_bytes: int, *, overwrite: bool = False
    ) -> int: ...

    @abstractmethod
    def read_text(self, workspace, rel_path: str, max_bytes: int) -> tuple[str, bool, int]: ...

    @abstractmethod
    def rename(self, workspace, rel_path: str, new_rel_path: str) -> None: ...

    @abstractmethod
    def delete_file(self, workspace, rel_path: str) -> None: ...

    @abstractmethod
    def delete_dir(self, workspace, rel_path: str) -> None: ...

    @abstractmethod
    def search(self, workspace, query: str, limit: int) -> list[StorageEntry]: ...


class LocalStorageProvider(StorageProvider):
    def ensure_layout(self, workspace) -> None:
        ensure_workspace_layout(workspace)

    def list_dir(self, workspace, rel_dir: str) -> list[StorageEntry]:
        rel_dir = normalize_relative_path(rel_dir, allow_empty=True)
        _ensure_s3_available(workspace, rel_dir)
        _, host_dir = resolve_workspace_path(workspace, rel_dir, must_exist=True)
        if not host_dir.is_dir():
            raise PathNotFound("Not a directory.")
        root = workspace_root(workspace).resolve(strict=False)

        entries: list[StorageEntry] = []
        for child in host_dir.iterdir():
            try:
                resolved = child.resolve(strict=True)
            except OSError:
                continue
            try:
                resolved.relative_to(root)
            except ValueError:
                continue  # symlink points outside the workspace: hide it
            if child.is_dir():
                kind = "dir"
                size = 0
            elif child.is_file():
                kind = "file"
                try:
                    size = resolved.stat().st_size
                except OSError:
                    size = 0
            else:
                continue
            rel = f"{rel_dir}/{child.name}" if rel_dir else child.name
            if (
                rel == path_services.S3_MOUNT_DIR
                and not path_services.is_s3_mounted(workspace)
            ):
                continue
            entries.append(
                StorageEntry(
                    path=rel,
                    name=child.name,
                    kind=kind,
                    size_bytes=size,
                    modified_at=self._modified(resolved),
                    source="s3"
                    if path_services.is_s3_path(rel)
                    else "local",
                )
            )
        entries.sort(key=lambda e: (e.kind != "dir", e.name.lower()))
        return entries

    def stat(self, workspace, rel_path: str) -> StorageEntry:
        _ensure_s3_available(workspace, rel_path)
        rel, host = resolve_workspace_path(workspace, rel_path, allow_empty=False, must_exist=True)
        source = "s3" if path_services.is_s3_path(rel) else "local"
        if host.is_dir():
            return StorageEntry(
                rel, display_name(rel), "dir", 0, self._modified(host), source
            )
        return StorageEntry(
            rel,
            display_name(rel),
            "file",
            host.stat().st_size,
            self._modified(host),
            source,
        )

    def exists(self, workspace, rel_path: str) -> bool:
        rel = normalize_relative_path(rel_path, allow_empty=True)
        if path_services.is_s3_path(rel) and not path_services.is_s3_mounted(workspace):
            return False
        try:
            _, host = resolve_workspace_path(workspace, rel, allow_empty=True)
        except (InvalidPath, PathNotFound):
            return False
        return host.exists()

    def mkdir(self, workspace, rel_path: str) -> None:
        rel = normalize_relative_path(rel_path, allow_empty=False)
        _ensure_s3_available(workspace, rel)
        rel, host = resolve_workspace_path(workspace, rel, allow_empty=False)
        if not parent_path(rel) == "":
            _, parent = resolve_workspace_path(
                workspace, parent_path(rel), allow_empty=True, must_exist=True
            )
            if not parent.is_dir():
                raise PathNotFound("Parent directory not found.")
        if host.exists():
            raise FileConflict("A file or directory already exists at that path.")
        host.mkdir()

    def write_file(
        self, workspace, rel_path: str, chunks, max_bytes: int, *, overwrite: bool = False
    ) -> int:
        rel = normalize_relative_path(rel_path, allow_empty=False)
        _ensure_s3_available(workspace, rel)
        rel, host = resolve_workspace_path(workspace, rel, allow_empty=False)
        parent_rel = parent_path(rel)
        _, parent = resolve_workspace_path(workspace, parent_rel, allow_empty=True, must_exist=True)
        if not parent.is_dir():
            raise PathNotFound("Parent directory not found.")
        if host.exists():
            if not overwrite:
                raise FileConflict("A file already exists at that path.")
            if not host.is_file():
                raise FileConflict("A directory already exists at that path.")

        tmp_path = parent / f".dnalinux-upload-{uuid.uuid4().hex}.tmp"
        total = 0
        try:
            with open(tmp_path, "xb") as fh:
                for chunk in chunks:
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise UploadTooLarge(
                            f"Upload exceeds the {max_bytes}-byte limit."
                        )
                    fh.write(chunk)
                fh.flush()
                os.fsync(fh.fileno())
            # Re-resolve after writing to close any symlink race.
            _, resolved_target = resolve_workspace_path(workspace, rel, allow_empty=False)
            if resolved_target.exists():
                if not overwrite:
                    raise FileConflict("A file already exists at that path.")
                if not resolved_target.is_file():
                    raise FileConflict("A directory already exists at that path.")
            os.replace(tmp_path, resolved_target)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
        return total

    def read_text(self, workspace, rel_path: str, max_bytes: int) -> tuple[str, bool, int]:
        _ensure_s3_available(workspace, rel_path)
        _, host = resolve_workspace_path(workspace, rel_path, allow_empty=False, must_exist=True)
        if not host.is_file():
            raise PathNotFound("Not a file.")
        size = host.stat().st_size
        with open(host, "rb") as fh:
            data = fh.read(max_bytes + 1)
        if b"\x00" in data[:4096]:
            from .errors import UnsupportedPreview

            raise UnsupportedPreview("Binary files are not previewable.")
        truncated = len(data) > max_bytes
        if truncated:
            data = data[:max_bytes]
        return data.decode("utf-8", "replace"), truncated, size

    def rename(self, workspace, rel_path: str, new_rel_path: str) -> None:
        rel = normalize_relative_path(rel_path, allow_empty=False)
        new_rel = normalize_relative_path(new_rel_path, allow_empty=False)
        _ensure_s3_available(workspace, rel)
        _ensure_s3_available(workspace, new_rel)
        if rel == path_services.S3_MOUNT_DIR or new_rel == path_services.S3_MOUNT_DIR:
            raise InvalidPath("The S3 mount point cannot be renamed.")
        if rel == new_rel:
            return
        _, source = resolve_workspace_path(workspace, rel, allow_empty=False, must_exist=True)
        _, target = resolve_workspace_path(workspace, new_rel, allow_empty=False)
        if os.path.ismount(source):
            raise InvalidPath("Mount points cannot be renamed.")
        _, target_parent = resolve_workspace_path(
            workspace, parent_path(new_rel), allow_empty=True, must_exist=True
        )
        if not target_parent.is_dir():
            raise PathNotFound("Target directory not found.")
        if target.exists():
            raise FileConflict("A file or directory already exists at the target path.")
        if source.is_dir():
            raise InvalidPath("Directories cannot be renamed through the file API.")
        try:
            os.rename(source, target)
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
            try:
                shutil.copy2(source, target)
                source.unlink()
            except Exception:
                try:
                    if target.is_file():
                        target.unlink()
                except OSError:
                    pass
                raise

    def delete_file(self, workspace, rel_path: str) -> None:
        _ensure_s3_available(workspace, rel_path)
        _, host = resolve_workspace_path(workspace, rel_path, allow_empty=False, must_exist=True)
        if os.path.ismount(host):
            raise InvalidPath("Mount points cannot be deleted.")
        if not host.is_file():
            raise InvalidPath("Not a file.")
        host.unlink()

    def delete_dir(self, workspace, rel_path: str) -> None:
        rel = normalize_relative_path(rel_path, allow_empty=False)
        _ensure_s3_available(workspace, rel)
        rel, host = resolve_workspace_path(workspace, rel, allow_empty=False, must_exist=True)
        if rel == "":
            raise InvalidPath("The workspace root cannot be deleted.")
        if rel == path_services.S3_MOUNT_DIR or os.path.ismount(host):
            raise InvalidPath("The S3 mount point cannot be deleted.")
        if host.is_symlink():
            raise InvalidPath("Symbolic links cannot be deleted.")
        if not host.is_dir():
            raise InvalidPath("Not a directory.")
        shutil.rmtree(host)

    def search(self, workspace, query: str, limit: int) -> list[StorageEntry]:
        query = (query or "").strip().lower()
        if not query:
            return []
        root = workspace_root(workspace).resolve(strict=False)
        results: list[StorageEntry] = []
        scanned = 0
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = [
                d
                for d in dirnames
                if not Path(dirpath, d).is_symlink()
                and not (Path(dirpath) == root and d == path_services.S3_MOUNT_DIR)
            ]
            for filename in filenames:
                scanned += 1
                if scanned > 50000:
                    return results
                if query not in filename.lower():
                    continue
                full = Path(dirpath, filename)
                try:
                    resolved = full.resolve(strict=True)
                    resolved.relative_to(root)
                except (OSError, ValueError):
                    continue
                rel = resolved.relative_to(root).as_posix()
                results.append(
                    StorageEntry(
                        path=rel,
                        name=filename,
                        kind="file",
                        size_bytes=resolved.stat().st_size,
                        modified_at=self._modified(resolved),
                    )
                )
                if len(results) >= limit:
                    return results
        results.sort(key=lambda e: e.path.lower())
        return results

    @staticmethod
    def _modified(path: Path) -> datetime | None:
        try:
            return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        except OSError:
            return None


storage = LocalStorageProvider()
