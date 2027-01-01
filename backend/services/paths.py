"""Workspace path safety.

Canonical paths look like ``/workspace/data/sample_R1.fastq.gz``. The host path is
never exposed through the API. Every workspace operation resolves through this
module, which rejects traversal, absolute paths, and symlink escapes.
"""
import contextlib
import errno
import fcntl
import os
import posixpath
import shutil
import subprocess
import time
from pathlib import Path

from django.conf import settings

from .errors import InvalidPath, PathNotFound

CANONICAL_PREFIX = "/workspace"
MAX_REL_PATH = 1024
MAX_COMPONENT = 255
S3_MOUNT_DIR = "s3"
WORKSPACE_SUBDIRS = ("data", "references", "results", "scripts", "runs", S3_MOUNT_DIR)


def normalize_relative_path(raw, *, allow_empty: bool = False) -> str:
    """Return a normalized workspace-relative POSIX path or raise InvalidPath."""
    if raw is None:
        raw = ""
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "strict")
    raw = str(raw).strip()

    if raw in ("", "."):
        if allow_empty:
            return ""
        raise InvalidPath("A path is required.")

    if "\x00" in raw or any(ord(ch) < 32 for ch in raw):
        raise InvalidPath("Path contains control characters.")

    if raw == CANONICAL_PREFIX:
        if allow_empty:
            return ""
        raise InvalidPath("A path is required.")
    if raw.startswith(CANONICAL_PREFIX + "/"):
        raw = raw[len(CANONICAL_PREFIX) + 1 :]
    elif raw.startswith("/") or raw.startswith("\\"):
        raise InvalidPath("Absolute paths are not allowed.")

    raw = raw.replace("\\", "/")
    if raw.startswith("/"):
        raise InvalidPath("Absolute paths are not allowed.")

    parts = []
    for part in raw.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise InvalidPath("Path traversal is not allowed.")
        if len(part) > MAX_COMPONENT:
            raise InvalidPath("A path component is too long.")
        parts.append(part)

    rel = "/".join(parts)
    if len(rel) > MAX_REL_PATH:
        raise InvalidPath("Path is too long.")
    if not rel and not allow_empty:
        raise InvalidPath("A path is required.")
    return rel


def canonical_to_relative(raw, *, allow_empty: bool = True) -> str:
    return normalize_relative_path(raw, allow_empty=allow_empty)


def canonical_path(rel: str) -> str:
    rel = normalize_relative_path(rel, allow_empty=True)
    return CANONICAL_PREFIX if not rel else f"{CANONICAL_PREFIX}/{rel}"


def parent_path(rel: str) -> str:
    rel = normalize_relative_path(rel, allow_empty=True)
    return posixpath.dirname(rel)


def join_relative(*parts: str) -> str:
    combined = "/".join(p.strip("/") for p in parts if p and p.strip("/"))
    return normalize_relative_path(combined, allow_empty=True)


def display_name(rel: str) -> str:
    rel = normalize_relative_path(rel, allow_empty=True)
    return posixpath.basename(rel)


def workspace_base_root() -> Path:
    return Path(settings.DNALINUX_WORKSPACE_ROOT).expanduser().resolve()


def workspace_root(workspace) -> Path:
    base = workspace_base_root()
    root = base / workspace.directory_name
    if root.is_symlink():
        raise InvalidPath("Workspace directory is not safe.")
    return root


def _is_within(base: Path, candidate: Path) -> bool:
    try:
        candidate.relative_to(base)
        return True
    except ValueError:
        return False


def s3_mount_path(workspace) -> Path:
    return workspace_root(workspace) / S3_MOUNT_DIR


def is_s3_path(rel_path: str) -> bool:
    rel = normalize_relative_path(rel_path, allow_empty=True)
    return rel == S3_MOUNT_DIR or rel.startswith(S3_MOUNT_DIR + "/")


def is_s3_mounted(workspace) -> bool:
    """True when the S3 mount is there and working."""
    path = s3_mount_path(workspace)
    try:
        return path.is_dir() and os.path.ismount(path)
    except OSError:
        return False


def _is_dead_mount(path: Path) -> bool:
    """True when the FUSE process is gone but its mount point was not released.

    ``os.path.ismount`` returns False for these, because it cannot read them.
    """
    try:
        os.lstat(path)
    except OSError as exc:
        return exc.errno in (errno.ENOTCONN, errno.ECONNABORTED)
    return False


def has_s3_mount(workspace) -> bool:
    """True when there is a mount to release, working or dead."""
    return is_s3_mounted(workspace) or _is_dead_mount(s3_mount_path(workspace))


def s3_state_dir() -> Path:
    return Path(settings.DNALINUX_S3_STATE_DIR).expanduser()


def s3_stop_marker_path(workspace) -> Path:
    return s3_state_dir() / "stop" / workspace.directory_name


@contextlib.contextmanager
def s3_workspace_lock(workspace, *, blocking: bool = True):
    """Cross-process lock serializing mount/unmount and workspace deletion."""
    lock_dir = s3_state_dir() / "locks"
    lock_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(lock_dir.parent, 0o700)
        os.chmod(lock_dir, 0o700)
    except OSError:
        pass
    path = lock_dir / f"{workspace.directory_name}.lock"
    handle = open(path, "a+")
    flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
    try:
        fcntl.flock(handle, flags)
    except BlockingIOError:
        handle.close()
        yield False
        return
    try:
        yield True
    finally:
        try:
            fcntl.flock(handle, fcntl.LOCK_UN)
        finally:
            handle.close()


def unmount_s3_mount(workspace, *, lazy: bool = False) -> None:
    """Unmount a workspace's FUSE S3 mount, working or dead, if there is one."""
    path = s3_mount_path(workspace)

    def attached() -> bool:
        return os.path.ismount(path) or _is_dead_mount(path)

    if not attached():
        return
    fusermount = getattr(settings, "DNALINUX_S3_FUSERMOUNT_BINARY", "fusermount3")
    commands = [
        [fusermount, "-u", str(path)],
        ["fusermount3", "-u", str(path)],
        ["fusermount", "-u", str(path)],
        ["umount", str(path)],
    ]
    if lazy:
        commands.append([fusermount, "-uz", str(path)])
        commands.append(["umount", "-l", str(path)])
    for command in commands:
        if shutil.which(command[0]) is None:
            continue
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0 and not attached():
            return
    if attached():
        raise OSError("Could not unmount the S3 workspace mount.")


def resolve_workspace_path(
    workspace,
    rel_path: str,
    *,
    allow_empty: bool = True,
    must_exist: bool = False,
) -> tuple[str, Path]:
    """Resolve a workspace-relative path to a host path, symlink-safe.

    Returns ``(normalized_relative_path, resolved_host_path)``.
    """
    rel = normalize_relative_path(rel_path, allow_empty=allow_empty)
    root = workspace_root(workspace)
    if not root.exists() or not root.is_dir():
        raise PathNotFound("Workspace directory is missing.")

    root_resolved = root.resolve(strict=False)
    candidate = (root / rel) if rel else root
    resolved = candidate.resolve(strict=False)

    if not _is_within(root_resolved, resolved):
        raise InvalidPath("Path escapes the workspace.")
    if must_exist and not resolved.exists():
        raise PathNotFound("Path not found.")
    return rel, resolved


def ensure_workspace_layout(workspace) -> Path:
    """Create ``<root>/<workspace-uuid>/{data,references,results,scripts,runs}``."""
    base = workspace_base_root()
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    root = workspace_root(workspace)
    root.mkdir(mode=0o700, exist_ok=True)
    try:
        os.chmod(root, 0o700)
    except OSError:
        pass
    for subdir in WORKSPACE_SUBDIRS:
        (root / subdir).mkdir(exist_ok=True)
    return root


def _remove_workspace_directory(resolved: Path) -> None:
    try:
        shutil.rmtree(resolved)
        return
    except OSError as exc:
        first_error = exc
    try:
        completed = subprocess.run(
            [
                settings.DNALINUX_PODMAN_BINARY,
                "unshare",
                "rm",
                "-rf",
                "--one-file-system",
                str(resolved),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OSError(
            f"Could not remove workspace data: {first_error}"
        ) from exc
    if completed.returncode != 0 or resolved.exists():
        raise OSError(
            "Could not remove workspace data: "
            f"{(completed.stderr or str(first_error)).strip()[:500]}"
        )


def delete_workspace_tree(workspace) -> None:
    """Delete a workspace directory after re-checking containment.

    Tool containers run as a subuid under rootless Podman, so their output
    directories may not be removable by the host user directly. Fall back to
    ``podman unshare rm -rf``, which runs with the same subuid mapping.

    The workspace S3 mount is unmounted first; objects in the bucket are never
    removed by deleting a workspace.
    """
    base = workspace_base_root()
    root = workspace_root(workspace)
    resolved = root.resolve(strict=False)
    if resolved == base or not _is_within(base, resolved):
        raise InvalidPath("Refusing to delete a path outside the workspace root.")
    if not resolved.exists():
        return

    marker = None
    try:
        s3_enabled = False
        try:
            from apps.s3.config import load_config

            s3_enabled = bool(load_config().enabled)
        except Exception:  # noqa: BLE001 - settings fallback outside Django app
            s3_enabled = bool(getattr(settings, "DNALINUX_S3_ENABLED", False))
        needs_s3_cleanup = bool(s3_enabled or has_s3_mount(workspace))
        if needs_s3_cleanup:
            unmount_error: OSError | None = None
            marker = s3_stop_marker_path(workspace)
            with s3_workspace_lock(workspace):
                marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                try:
                    os.chmod(marker.parent.parent, 0o700)
                    os.chmod(marker.parent, 0o700)
                except OSError:
                    pass
                marker.write_text("deleting\n", encoding="utf-8")
                try:
                    unmount_s3_mount(workspace)
                except OSError as exc:
                    unmount_error = exc
            # The lock is released so the S3 mount manager can reconcile the
            # stop marker, terminate rclone, and release the FUSE mount. The
            # web service runs with NoNewPrivileges, so setuid fusermount may
            # fail there while the mount manager succeeds via process shutdown.
            deadline = time.monotonic() + 15
            while has_s3_mount(workspace) and time.monotonic() < deadline:
                time.sleep(0.1)
            if has_s3_mount(workspace):
                lazy_error: OSError | None = None
                with s3_workspace_lock(workspace):
                    try:
                        unmount_s3_mount(workspace, lazy=True)
                    except OSError as exc:
                        lazy_error = exc
                deadline = time.monotonic() + 5
                while has_s3_mount(workspace) and time.monotonic() < deadline:
                    time.sleep(0.1)
                if has_s3_mount(workspace):
                    raise (
                        lazy_error
                        or unmount_error
                        or OSError("Could not unmount the S3 workspace mount.")
                    )
            with s3_workspace_lock(workspace):
                _remove_workspace_directory(resolved)
        else:
            _remove_workspace_directory(resolved)
    finally:
        if marker is not None:
            try:
                marker.unlink()
            except OSError:
                pass
