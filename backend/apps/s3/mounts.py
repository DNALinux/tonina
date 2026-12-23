"""Reconcile per-workspace rclone FUSE mounts for S3.

The manager mirrors the Runtime Service pattern: a single long-running process
that polls state, starts/stops ``rclone mount`` children with argv arrays, and
writes a sanitized status file for the API/UI. Credentials stay in the
generated rclone config (mode 0600); this module never logs or returns them.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings

from services import paths as path_services
from services.errors import InvalidPath, PathNotFound

from .config import (
    S3Config,
    S3ConfigError,
    config_fingerprint,
    load_config,
    rclone_config_text,
    sanitize_text,
    utc_now_iso,
    workspace_remote,
    workspace_remote_path,
    write_rclone_config,
)

MOUNTS_FILENAME = "mounts.json"
RETRY_SECONDS = 30.0
STARTUP_TIMEOUT_SECONDS = 60.0


@dataclass
class MountedChild:
    workspace_id: str
    directory_name: str
    name: str
    process: subprocess.Popen
    log_path: Path
    fingerprint: str
    remote: str
    mount_dir: Path
    started_at: float


def _state_dir() -> Path:
    directory = Path(settings.DNALINUX_S3_STATE_DIR).expanduser()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    return directory


def _status_path() -> Path:
    return _state_dir() / MOUNTS_FILENAME


def _logs_dir() -> Path:
    directory = _state_dir() / "logs"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    return directory


def _write_json_atomic(path: Path, payload: dict) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        os.chmod(path, 0o600)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def read_status() -> dict:
    path = _status_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"updated_at": None, "manager_pid": None, "mounts": []}
    if not isinstance(data, dict):
        return {"updated_at": None, "manager_pid": None, "mounts": []}
    return data


def _pid_alive(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _log_tail(path: Path, max_bytes: int = 4096) -> str:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - max_bytes))
            data = handle.read()
    except OSError:
        return ""
    return data.decode("utf-8", "replace").strip()


def _ensure_rclone_config(config: S3Config) -> None:
    path = config.rclone_config_path
    text = rclone_config_text(config)
    try:
        current = path.read_text(encoding="utf-8")
        mode = path.stat().st_mode & 0o777
    except OSError:
        current = None
        mode = None
    if current != text or mode != 0o600:
        write_rclone_config(config)


def mount_argv(config: S3Config, workspace, mount_dir: Path) -> list[str]:
    remote = workspace_remote(config, workspace)
    cache_dir = _state_dir() / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    return [
        config.rclone_binary,
        "--config",
        str(config.rclone_config_path),
        "--cache-dir",
        str(cache_dir),
        "mount",
        remote,
        str(mount_dir),
        "--vfs-cache-mode",
        config.vfs_cache_mode,
        "--vfs-cache-max-size",
        config.vfs_cache_max_size,
        "--dir-cache-time",
        "30s",
        "--poll-interval",
        "30s",
        "--allow-other",
        "--file-perms",
        "0666",
        "--dir-perms",
        "0777",
        "--log-level",
        "INFO",
    ]


class S3MountManager:
    def __init__(self, poll_seconds: float | None = None):
        self.poll_seconds = (
            float(poll_seconds)
            if poll_seconds is not None
            else float(settings.DNALINUX_S3_MOUNT_POLL_SECONDS)
        )
        self.children: dict[str, MountedChild] = {}
        self._retry_after: dict[str, tuple[str, float, str]] = {}
        self._stopping = False
        self._statuses: dict[str, dict] = {}
        self._manager_pid = os.getpid()

    # --- status -----------------------------------------------------------

    def _base_entry(self, workspace) -> dict:
        return {
            "workspace_id": str(getattr(workspace, "id", "")),
            "workspace_name": getattr(workspace, "name", ""),
            "directory_name": workspace.directory_name,
            "state": "stopped",
            "bucket": "",
            "prefix": "",
            "remote": "",
            "pid": None,
            "error": "",
            "started_at": None,
            "updated_at": utc_now_iso(),
        }

    def _set_status(self, workspace, **fields) -> dict:
        entry = self._base_entry(workspace)
        entry.update(fields)
        self._statuses[workspace.directory_name] = entry
        return entry

    def write_status(self, config: S3Config | None = None) -> None:
        payload = {
            "updated_at": utc_now_iso(),
            "manager_pid": self._manager_pid,
            "config": {
                "enabled": bool(config.enabled) if config else False,
                "ready": bool(config.ready) if config else False,
                "credential_mode": config.credential_mode if config else "",
                "bucket": config.bucket if config else "",
                "prefix": config.prefix if config else "",
                "errors": config.errors if config else [],
            },
            "mounts": sorted(
                self._statuses.values(),
                key=lambda item: (item.get("workspace_name") or "").lower(),
            ),
        }
        _write_json_atomic(_status_path(), payload)

    # --- child lifecycle --------------------------------------------------

    def _stop_child(self, directory_name: str, *, lazy: bool = False) -> None:
        child = self.children.pop(directory_name, None)
        workspace = getattr(child, "workspace", None)
        if child is not None:
            process = child.process
            if process.poll() is None:
                try:
                    process.terminate()
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
                except OSError:
                    pass
            if workspace is not None:
                try:
                    path_services.unmount_s3_mount(workspace, lazy=lazy)
                except OSError:
                    pass

    def _stop_workspace_child(self, directory_name: str, *, lazy: bool = False) -> None:
        child = self.children.get(directory_name)
        if child is not None:
            self._stop_child(directory_name, lazy=lazy)

    def _spawn(self, config: S3Config, workspace, mount_dir: Path) -> MountedChild:
        _ensure_rclone_config(config)
        log_path = _logs_dir() / f"{workspace.directory_name}.log"
        fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.chmod(log_path, 0o600)
        except OSError:
            pass
        log_handle = os.fdopen(fd, "wb")
        argv = mount_argv(config, workspace, mount_dir)
        try:
            process = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
        except OSError:
            log_handle.close()
            raise
        finally:
            try:
                log_handle.close()
            except OSError:
                pass
        child = MountedChild(
            workspace_id=str(getattr(workspace, "id", "")),
            directory_name=workspace.directory_name,
            name=getattr(workspace, "name", ""),
            process=process,
            log_path=log_path,
            fingerprint=config_fingerprint(config),
            remote=workspace_remote_path(config, workspace),
            mount_dir=mount_dir,
            started_at=time.monotonic(),
        )
        child.workspace = workspace  # type: ignore[attr-defined]
        self.children[workspace.directory_name] = child
        return child

    # --- reconciliation ---------------------------------------------------

    def _workspace_root_ok(self, workspace) -> bool:
        try:
            root = path_services.workspace_root(workspace)
        except InvalidPath:
            return False
        return root.is_dir()

    def _stop_because_unwanted(
        self,
        workspace,
        config: S3Config,
        state: str,
        error: str = "",
    ) -> None:
        directory = workspace.directory_name
        self._stop_workspace_child(directory, lazy=True)
        if path_services.is_s3_mounted(workspace):
            try:
                path_services.unmount_s3_mount(workspace, lazy=True)
            except OSError as exc:
                error = error or str(exc)
                state = "error"
        remote = ""
        bucket = ""
        prefix = ""
        if config.bucket:
            try:
                remote = workspace_remote_path(config, workspace)
                bucket = config.bucket
                prefix = config.prefix
            except S3ConfigError:
                pass
        self._set_status(
            workspace,
            state=state,
            bucket=bucket,
            prefix=prefix,
            remote=remote,
            error=error,
        )

    def _reconcile_workspace(self, workspace, config: S3Config) -> None:
        directory = workspace.directory_name
        marker = path_services.s3_stop_marker_path(workspace)
        if marker.exists():
            self._stop_because_unwanted(workspace, config, "stopped")
            return

        if not config.ready:
            state = "disabled" if not config.enabled else "error"
            error = ""
            if config.enabled:
                error = "; ".join(config.errors) or "S3 configuration is incomplete."
            self._stop_because_unwanted(workspace, config, state, error)
            return

        if not self._workspace_root_ok(workspace):
            self._stop_because_unwanted(
                workspace, config, "error", "Workspace directory is missing."
            )
            return

        try:
            remote_path = workspace_remote_path(config, workspace)
        except S3ConfigError as exc:
            self._stop_because_unwanted(workspace, config, "error", str(exc))
            return

        mount_dir = path_services.s3_mount_path(workspace)
        fingerprint = config_fingerprint(config)
        child = self.children.get(directory)

        if child is not None:
            returncode = child.process.poll()
            if returncode is not None:
                tail = sanitize_text(_log_tail(child.log_path), config)
                error = (
                    f"rclone mount exited with code {returncode}."
                    + (f" {tail[-400:]}" if tail else "")
                )
                self._stop_child(directory, lazy=True)
                self._retry_after[directory] = (
                    fingerprint,
                    time.monotonic() + RETRY_SECONDS,
                    error,
                )
                self._set_status(
                    workspace,
                    state="error",
                    bucket=config.bucket,
                    prefix=config.prefix,
                    remote=remote_path,
                    error=error,
                )
                return
            if (
                child.fingerprint == fingerprint
                and path_services.is_s3_mounted(workspace)
            ):
                self._retry_after.pop(directory, None)
                self._set_status(
                    workspace,
                    state="mounted",
                    bucket=config.bucket,
                    prefix=config.prefix,
                    remote=remote_path,
                    pid=child.process.pid,
                    started_at=datetime.fromtimestamp(
                        time.time() - (time.monotonic() - child.started_at),
                        tz=timezone.utc,
                    ).isoformat(),
                )
                return
            if child.fingerprint == fingerprint and not path_services.is_s3_mounted(workspace):
                if time.monotonic() - child.started_at < STARTUP_TIMEOUT_SECONDS:
                    self._set_status(
                        workspace,
                        state="mounting",
                        bucket=config.bucket,
                        prefix=config.prefix,
                        remote=remote_path,
                        pid=child.process.pid,
                    )
                    return
                error = "S3 mount did not become ready before the startup timeout."
                self._stop_child(directory, lazy=True)
                self._retry_after[directory] = (
                    fingerprint,
                    time.monotonic() + RETRY_SECONDS,
                    error,
                )
                self._set_status(
                    workspace,
                    state="error",
                    bucket=config.bucket,
                    prefix=config.prefix,
                    remote=remote_path,
                    error=error,
                )
                return
            # Config changed: stop the old mount and fall through to remount.
            self._stop_child(directory, lazy=False)

        if path_services.is_s3_mounted(workspace):
            # Adopt or clean up a mount left by a previous manager process.
            try:
                path_services.unmount_s3_mount(workspace, lazy=True)
            except OSError as exc:
                self._set_status(
                    workspace,
                    state="error",
                    bucket=config.bucket,
                    prefix=config.prefix,
                    remote=remote_path,
                    error=str(exc),
                )
                return

        retry = self._retry_after.get(directory)
        if retry is not None and retry[0] == fingerprint and time.monotonic() < retry[1]:
            self._set_status(
                workspace,
                state="error",
                bucket=config.bucket,
                prefix=config.prefix,
                remote=remote_path,
                error=retry[2],
            )
            return

        try:
            mount_dir.mkdir(exist_ok=True, mode=0o755)
        except OSError as exc:
            self._set_status(
                workspace,
                state="error",
                bucket=config.bucket,
                prefix=config.prefix,
                remote=remote_path,
                error=f"Could not create S3 mount point: {exc}",
            )
            return
        if not path_services.is_s3_mounted(workspace):
            try:
                if any(mount_dir.iterdir()):
                    self._set_status(
                        workspace,
                        state="error",
                        bucket=config.bucket,
                        prefix=config.prefix,
                        remote=remote_path,
                        error="S3 mount point is not empty.",
                    )
                    return
            except OSError as exc:
                self._set_status(
                    workspace,
                    state="error",
                    bucket=config.bucket,
                    prefix=config.prefix,
                    remote=remote_path,
                    error=f"Could not inspect S3 mount point: {exc}",
                )
                return

        try:
            child = self._spawn(config, workspace, mount_dir)
        except (OSError, S3ConfigError) as exc:
            error = sanitize_text(str(exc), config)
            self._retry_after[directory] = (
                fingerprint,
                time.monotonic() + RETRY_SECONDS,
                error,
            )
            self._set_status(
                workspace,
                state="error",
                bucket=config.bucket,
                prefix=config.prefix,
                remote=remote_path,
                error=error,
            )
            return

        self._set_status(
            workspace,
            state="mounting",
            bucket=config.bucket,
            prefix=config.prefix,
            remote=remote_path,
            pid=child.process.pid,
        )

    def reconcile_once(self, workspaces=None, config: S3Config | None = None, *, write_status: bool = True) -> dict:
        if workspaces is None:
            from apps.workspaces.models import Workspace

            workspaces = list(Workspace.objects.all())
        workspaces = list(workspaces)
        config = config or load_config()
        if config.ready:
            try:
                _ensure_rclone_config(config)
            except OSError:
                pass

        current_dirs = {workspace.directory_name for workspace in workspaces}
        for directory in list(self.children):
            if directory not in current_dirs:
                self._stop_child(directory, lazy=True)
        for directory in list(self._statuses):
            if directory not in current_dirs:
                self._statuses.pop(directory, None)
        for directory in list(self._retry_after):
            if directory not in current_dirs:
                self._retry_after.pop(directory, None)

        for workspace in workspaces:
            directory = workspace.directory_name
            with path_services.s3_workspace_lock(
                workspace, blocking=False
            ) as acquired:
                if not acquired:
                    if directory not in self._statuses:
                        self._set_status(workspace, state="pending")
                    continue
                self._reconcile_workspace(workspace, config)

        if write_status:
            self.write_status(config)
        return read_status()

    def shutdown(self) -> None:
        self._stopping = True
        for directory in list(self.children):
            self._stop_child(directory, lazy=True)
        for workspace_status in self._statuses.values():
            if workspace_status.get("state") in {"mounted", "mounting"}:
                workspace_status["state"] = "stopped"
                workspace_status["pid"] = None
                workspace_status["updated_at"] = utc_now_iso()
        try:
            self.write_status()
        except OSError:
            pass

    def run_forever(self) -> None:
        stopping = {"value": False}

        def handle_signal(signum, frame):  # noqa: ARG001
            stopping["value"] = True

        previous_int = signal.signal(signal.SIGINT, handle_signal)
        previous_term = signal.signal(signal.SIGTERM, handle_signal)
        try:
            while not stopping["value"]:
                try:
                    self.reconcile_once()
                except Exception:  # noqa: BLE001 - keep the reconciler alive
                    pass
                deadline = time.monotonic() + self.poll_seconds
                while not stopping["value"] and time.monotonic() < deadline:
                    time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
        finally:
            self.shutdown()
            signal.signal(signal.SIGINT, previous_int)
            signal.signal(signal.SIGTERM, previous_term)


def status_summary(workspaces=None) -> dict:
    status = read_status()
    if workspaces is None:
        from apps.workspaces.models import Workspace

        workspaces = list(Workspace.objects.all())
    config = load_config()
    by_directory = {
        entry.get("directory_name"): entry
        for entry in status.get("mounts") or []
        if isinstance(entry, dict)
    }
    mounts = []
    for workspace in workspaces:
        entry = dict(
            by_directory.get(
                workspace.directory_name,
                {
                    "workspace_id": str(workspace.id),
                    "workspace_name": workspace.name,
                    "directory_name": workspace.directory_name,
                    "state": "stopped",
                    "bucket": config.bucket,
                    "prefix": config.prefix,
                    "remote": "",
                    "pid": None,
                    "error": "",
                    "started_at": None,
                    "updated_at": None,
                },
            )
        )
        entry["mounted"] = path_services.is_s3_mounted(workspace)
        mounts.append(entry)
    manager_pid = status.get("manager_pid")
    return {
        "updated_at": status.get("updated_at"),
        "manager_running": _pid_alive(manager_pid),
        "manager_pid": manager_pid if _pid_alive(manager_pid) else None,
        "config": config.public_dict(),
        "mounts": mounts,
    }
