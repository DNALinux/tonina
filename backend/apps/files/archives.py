"""Streaming ZIP archives for workspace directories."""

from __future__ import annotations

import os
import time
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from services import paths as path_services
from services.errors import InvalidPath, StorageUnavailable
from services.paths import resolve_workspace_path, workspace_root

CHUNK_SIZE = 1024 * 1024
_DIR_MODE = 0o40755


class _Sink:
    """Write-only file object that buffers bytes until the response drains them.

    ``zipfile`` treats a file object without ``seek`` as non-seekable and emits
    data descriptors, so entries can be streamed without knowing their sizes
    up front.
    """

    def __init__(self) -> None:
        self._buffer = bytearray()
        self._position = 0

    def write(self, data: bytes) -> int:
        self._buffer.extend(data)
        self._position += len(data)
        return len(data)

    def tell(self) -> int:
        return self._position

    def flush(self) -> None:
        pass

    def drain(self) -> bytes:
        data = bytes(self._buffer)
        self._buffer.clear()
        return data


@dataclass(frozen=True)
class _Entry:
    kind: str
    name: str
    source: Path | None
    stat: os.stat_result | None


def _date_time(stat: os.stat_result | None) -> tuple[int, int, int, int, int, int]:
    if stat is None:
        return (1980, 1, 1, 0, 0, 0)
    stamp = time.localtime(stat.st_mtime)[:6]
    if stamp[0] < 1980:
        return (1980, 1, 1, 0, 0, 0)
    if stamp[0] > 2107:
        return (2107, 12, 31, 23, 59, 58)
    return stamp  # type: ignore[return-value]


def _zip_info(entry: _Entry) -> zipfile.ZipInfo:
    if entry.kind == "dir":
        info = zipfile.ZipInfo(f"{entry.name}/", _date_time(entry.stat))
        info.external_attr = (_DIR_MODE << 16) | 0x10
        info.compress_type = zipfile.ZIP_STORED
        return info
    mode = (entry.stat.st_mode & 0o777) if entry.stat is not None else 0o644
    info = zipfile.ZipInfo(entry.name, _date_time(entry.stat))
    info.external_attr = (0o100000 | mode) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


def _is_within(path: Path, root: Path) -> bool:
    return path == root or path.is_relative_to(root)


def _iter_entries(base: Path, workspace_dir: Path) -> Iterator[_Entry]:
    """Yield directories and files below ``base`` in stable order.

    Symlinks are followed only when their resolved target stays inside the
    workspace; escaping links and non-regular files are skipped. Recursion
    tracks resolved directories so link cycles terminate.
    """
    seen_dirs: set[Path] = set()

    def walk(logical_dir: Path, io_dir: Path) -> Iterator[_Entry]:
        try:
            resolved_dir = io_dir.resolve()
        except OSError:
            return
        if resolved_dir in seen_dirs:
            return
        seen_dirs.add(resolved_dir)
        try:
            children = sorted(io_dir.iterdir(), key=lambda item: item.name)
        except OSError:
            return

        for child in children:
            try:
                resolved = child.resolve()
            except OSError:
                continue
            if not _is_within(resolved, workspace_dir):
                continue
            logical = logical_dir / child.name
            try:
                rel = logical.relative_to(base).as_posix()
                stat = resolved.stat()
            except (OSError, ValueError):
                continue

            if resolved.is_dir():
                yield _Entry("dir", rel, None, stat)
                yield from walk(logical, resolved)
            elif resolved.is_file():
                yield _Entry("file", rel, resolved, stat)

    yield from walk(base, base)


def _drain(sink: _Sink) -> Iterator[bytes]:
    data = sink.drain()
    if data:
        yield data


def stream_directory_zip(workspace, rel_path: str) -> tuple[str, Iterator[bytes]]:
    """Resolve ``rel_path`` and return ``(relative_dir, zip_byte_stream)``."""
    normalized = path_services.normalize_relative_path(rel_path, allow_empty=False)
    if path_services.is_s3_path(normalized) and not path_services.is_s3_mounted(workspace):
        raise StorageUnavailable("S3 storage is not mounted for this workspace.")
    rel, base = resolve_workspace_path(
        workspace, rel_path, allow_empty=False, must_exist=True
    )
    if not base.is_dir():
        raise InvalidPath("Not a directory.")
    workspace_dir = workspace_root(workspace).resolve()

    def generate() -> Iterator[bytes]:
        sink = _Sink()
        with zipfile.ZipFile(
            sink, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True
        ) as archive:
            for entry in _iter_entries(base, workspace_dir):
                info = _zip_info(entry)
                if entry.kind == "dir":
                    archive.writestr(info, b"")
                    yield from _drain(sink)
                    continue

                assert entry.source is not None
                try:
                    source = open(entry.source, "rb")
                except OSError:
                    continue
                with source, archive.open(info, "w") as destination:
                    while True:
                        chunk = source.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        destination.write(chunk)
                        yield from _drain(sink)
            yield from _drain(sink)
        yield from _drain(sink)

    return rel, generate()
