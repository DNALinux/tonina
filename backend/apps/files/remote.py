"""Direct public-URL fetch/download for the assistant.

These helpers deliberately do not require a catalog plan or user approval. They
are limited to public http(s) destinations: every actual TCP peer is checked,
redirects are followed manually, and responses are streamed with a size cap.
Downloaded bytes are untrusted research data and are never executed.
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import posixpath
import re
import ssl
import uuid
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

import httpcore
from django.conf import settings

from services.errors import InvalidPath, PathNotFound
from services.paths import (
    join_relative,
    normalize_relative_path,
    resolve_workspace_path,
)

from .services import register_file

_REDIRECTS = {301, 302, 303, 307, 308}
_TEXT_MIMES = {
    "application/json",
    "application/xml",
    "application/xhtml+xml",
    "application/yaml",
    "application/x-yaml",
    "application/rss+xml",
    "application/atom+xml",
    "application/ld+json",
}
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_CHARSET_RE = re.compile(r"charset\s*=\s*[\"']?([A-Za-z0-9._-]+)", re.I)
_FILENAME_STAR_RE = re.compile(
    r"filename\*\s*=\s*(?:UTF-8'')?([^;]+)", re.I
)
_FILENAME_RE = re.compile(r"filename\s*=\s*[\"']?([^;\"]+)", re.I)
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._()+,\-]+")


class RemoteError(Exception):
    pass


class RemoteUnsafe(RemoteError):
    pass


class RemoteTooLarge(RemoteError):
    pass


def _public_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(str(value).split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return bool(
        address.is_global
        and not address.is_private
        and not address.is_loopback
        and not address.is_link_local
        and not address.is_multicast
        and not address.is_reserved
        and not address.is_unspecified
    )


class _PublicNetworkBackend(httpcore.SyncBackend):
    """Reject a connection after seeing the actual peer address.

    Checking the peer after connect defeats DNS rebinding: a hostname cannot
    resolve publicly during validation and privately at connection time.
    """

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        stream = super().connect_tcp(
            host,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )
        try:
            peer = stream.get_extra_info("server_addr")
            if not peer or not _public_ip(peer[0]):
                raise httpcore.ConnectError(
                    f"Refusing to connect to non-public address {peer!r}."
                )
        except Exception:
            stream.close()
            raise
        return stream


def _validate_url(raw: str) -> str:
    value = str(raw or "").strip()
    if not value or len(value) > 4096 or _CONTROL_RE.search(value):
        raise RemoteError("URL is invalid.")
    parts = urlsplit(value)
    if parts.scheme.lower() not in {"http", "https"}:
        raise RemoteUnsafe("Only public http(s) URLs can be fetched.")
    if not parts.hostname:
        raise RemoteError("URL has no hostname.")
    if parts.username or parts.password:
        raise RemoteUnsafe("URLs with embedded credentials are not allowed.")
    try:
        port = parts.port
    except ValueError as exc:
        raise RemoteError("URL port is invalid.") from exc
    if port is not None and not 1 <= port <= 65535:
        raise RemoteError("URL port is invalid.")
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.rsplit("@", 1)[-1],
            parts.path or "/",
            parts.query,
            "",
        )
    )


class RemoteStream:
    """One followed-to-final-response HTTP(s) stream."""

    def __init__(self, url: str, *, max_redirects: int = 5):
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl.create_default_context(),
            max_connections=1,
            network_backend=_PublicNetworkBackend(),
        )
        self._response = None
        self._stream_cm = None
        self.url = _validate_url(url)
        self._open(max_redirects)

    def _open(self, max_redirects: int) -> None:
        timeout = float(settings.DNALINUX_REMOTE_TIMEOUT_SECONDS)
        headers = [
            (b"User-Agent", b"DNALinux/1.0 (+https://dnalinux.com)"),
            (b"Accept", b"*/*"),
            (b"Accept-Encoding", b"identity"),
        ]
        extensions = {
            "timeout": {
                "connect": min(timeout, 20.0),
                "read": timeout,
                "write": 30.0,
                "pool": 20.0,
            }
        }
        current = self.url
        for _ in range(max_redirects + 1):
            cm = self._pool.stream(
                "GET", current, headers=headers, extensions=extensions
            )
            try:
                response = cm.__enter__()
            except httpcore.TimeoutException as exc:
                self.close()
                raise RemoteError("Remote request timed out.") from exc
            except httpcore.NetworkError as exc:
                self.close()
                raise RemoteError(f"Could not fetch URL: {exc}") from exc
            except httpcore.ProtocolError as exc:
                self.close()
                raise RemoteError(f"Remote protocol error: {exc}") from exc
            if response.status in _REDIRECTS:
                location = self.header("location", response=response)
                cm.__exit__(None, None, None)
                if not location:
                    raise RemoteError("Redirect response had no Location header.")
                current = _validate_url(urljoin(current, location))
                continue
            self._response = response
            self._stream_cm = cm
            self.url = current
            return
        raise RemoteError("Too many redirects.")

    @property
    def status(self) -> int:
        return int(self._response.status)

    def header(self, name: str, *, response=None) -> str:
        response = response or self._response
        target = name.lower().encode("ascii")
        for key, value in response.headers:
            if key.lower() == target:
                return value.decode("latin-1")
        return ""

    def iter_bytes(self, chunk_size: int = 64 * 1024):
        try:
            for chunk in self._response.iter_stream():
                if chunk:
                    yield chunk
        except httpcore.TimeoutException as exc:
            raise RemoteError("Remote response timed out.") from exc
        except (httpcore.NetworkError, httpcore.ProtocolError) as exc:
            raise RemoteError(f"Remote response failed: {exc}") from exc

    def close(self) -> None:
        try:
            if self._stream_cm is not None:
                self._stream_cm.__exit__(None, None, None)
                self._stream_cm = None
            elif self._response is not None:
                self._response.close()
        finally:
            self._pool.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def _mime(content_type: str) -> str:
    return content_type.split(";", 1)[0].strip().lower()


def _is_text_mime(mime: str) -> bool:
    return not mime or mime.startswith("text/") or mime in _TEXT_MIMES


def _charset(content_type: str) -> str:
    match = _CHARSET_RE.search(content_type)
    return match.group(1) if match else "utf-8"


def fetch_text(url: str, *, max_bytes: int | None = None) -> dict:
    hard_limit = int(settings.DNALINUX_FETCH_MAX_BYTES)
    requested = hard_limit if max_bytes is None else int(max_bytes)
    limit = max(1, min(requested, hard_limit))
    with RemoteStream(url) as stream:
        if stream.status >= 400:
            raise RemoteError(f"Remote server returned HTTP {stream.status}.")
        content_type = stream.header("content-type")
        mime = _mime(content_type)
        if not _is_text_mime(mime):
            raise RemoteError(
                f"Response is {mime or 'binary'}, not text; use download_url instead."
            )
        chunks: list[bytes] = []
        total = 0
        truncated = False
        for chunk in stream.iter_bytes():
            remaining = limit - total
            if len(chunk) > remaining:
                chunks.append(chunk[:remaining])
                total += remaining
                truncated = True
                break
            chunks.append(chunk)
            total += len(chunk)
        raw = b"".join(chunks)
        try:
            text = raw.decode(_charset(content_type), errors="replace")
        except LookupError:
            text = raw.decode("utf-8", errors="replace")
        return {
            "url": stream.url,
            "status": stream.status,
            "content_type": content_type,
            "text": text,
            "bytes_read": total,
            "truncated": truncated,
        }


def _inferred_filename(content_disposition: str, url: str) -> str:
    for pattern in (_FILENAME_STAR_RE, _FILENAME_RE):
        match = pattern.search(content_disposition or "")
        if match:
            return match.group(1).strip().strip("\"'")
    path = urlsplit(url).path
    return posixpath.basename(unquote(path)) or "download"


def _safe_name(raw: str) -> str:
    value = unquote(str(raw or "")).strip()
    value = value.replace("\\", "/").rsplit("/", 1)[-1]
    value = _CONTROL_RE.sub("", value)
    value = _SAFE_NAME_RE.sub("_", value).strip(" .")
    if not value or value in {".", ".."}:
        value = "download"
    if len(value) > 180:
        stem, suffix = os.path.splitext(value)
        suffix = suffix[:24]
        value = stem[: 180 - len(suffix)] + suffix
    return value


def _target_path(
    workspace,
    requested: str | None,
    inferred: str,
    *,
    overwrite: bool,
) -> tuple[str, Path]:
    filename = _safe_name(inferred)
    if requested is not None and str(requested).strip():
        raw = str(requested).strip()
        if raw.endswith("/"):
            dir_rel = normalize_relative_path(raw, allow_empty=False)
        else:
            rel = normalize_relative_path(raw, allow_empty=False)
            _, candidate = resolve_workspace_path(workspace, rel, must_exist=False)
            if candidate.is_dir():
                dir_rel = rel
            else:
                dir_rel = posixpath.dirname(rel)
                filename = _safe_name(posixpath.basename(rel))
    else:
        dir_rel = "data/downloads"

    dir_rel = normalize_relative_path(dir_rel, allow_empty=True)
    _, dir_host = resolve_workspace_path(
        workspace, dir_rel, allow_empty=True, must_exist=False
    )
    try:
        dir_host.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RemoteError("Could not create the download directory.") from exc
    _, dir_host = resolve_workspace_path(
        workspace, dir_rel, allow_empty=True, must_exist=True
    )
    if not dir_host.is_dir():
        raise RemoteError("Download destination is not a directory.")

    stem, suffix = os.path.splitext(filename)
    candidate_name = filename
    counter = 1
    while True:
        candidate_rel = join_relative(dir_rel, candidate_name)
        _, target = resolve_workspace_path(
            workspace, candidate_rel, allow_empty=False, must_exist=False
        )
        if overwrite or not target.exists():
            return candidate_rel, target
        candidate_name = f"{stem}-{counter}{suffix}"
        counter += 1
        if counter > 9999:
            raise RemoteError("Could not choose an unused download filename.")


def download_url(
    workspace,
    url: str,
    *,
    path: str | None = None,
    overwrite: bool = False,
) -> dict:
    limit = int(settings.DNALINUX_MAX_DOWNLOAD_BYTES)
    with RemoteStream(url) as stream:
        if not 200 <= stream.status < 300:
            raise RemoteError(f"Remote server returned HTTP {stream.status}.")
        content_type = stream.header("content-type")
        declared = stream.header("content-length")
        if declared.isdigit() and int(declared) > limit:
            raise RemoteTooLarge(
                f"Remote file is larger than the {limit}-byte download limit."
            )
        filename = _inferred_filename(
            stream.header("content-disposition"), stream.url
        )
        rel, target = _target_path(
            workspace, path, filename, overwrite=overwrite
        )
        temp = target.parent / f".download-{uuid.uuid4().hex}.part"
        digest = hashlib.sha256()
        total = 0
        try:
            with temp.open("xb") as handle:
                for chunk in stream.iter_bytes():
                    total += len(chunk)
                    if total > limit:
                        raise RemoteTooLarge(
                            f"Download exceeded the {limit}-byte limit."
                        )
                    handle.write(chunk)
                    digest.update(chunk)
            os.replace(temp, target)
        except Exception:
            try:
                temp.unlink()
            except OSError:
                pass
            raise
        file_obj = register_file(workspace, rel, size_bytes=total)
        return {
            "file_id": str(file_obj.id),
            "path": rel,
            "name": posixpath.basename(rel),
            "size_bytes": total,
            "sha256": digest.hexdigest(),
            "content_type": content_type,
            "url": stream.url,
            "overwrote_existing": bool(overwrite),
        }
