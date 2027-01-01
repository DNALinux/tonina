import errno
import json
import os
import stat
import time
from pathlib import Path

import pytest

from apps.s3 import mounts as s3_mounts
from apps.s3.config import load_config
from services import paths as path_services

pytestmark = pytest.mark.django_db


def _write_script(path: Path, body: str) -> Path:
    path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _wait_lines(path: Path, expected: int, timeout: float = 3.0) -> list[str]:
    deadline = time.monotonic() + timeout
    lines: list[str] = []
    while time.monotonic() < deadline:
        try:
            lines = path.read_text().splitlines()
        except OSError:
            lines = []
        if len(lines) >= expected:
            return lines
        time.sleep(0.02)
    return lines


@pytest.fixture
def mount_sim(monkeypatch):
    state = {"mounted": False, "unmounted": []}

    def is_mounted(workspace):
        return state["mounted"]

    def unmount(workspace, *, lazy=False):
        state["unmounted"].append((workspace.directory_name, lazy))
        state["mounted"] = False

    monkeypatch.setattr(path_services, "is_s3_mounted", is_mounted)
    monkeypatch.setattr(path_services, "unmount_s3_mount", unmount)
    return state


def _configure(settings, tmp_path, script):
    settings.DNALINUX_S3_ENABLED = True
    settings.DNALINUX_S3_BUCKET = "test-bucket"
    settings.DNALINUX_S3_PREFIX = "team"
    settings.DNALINUX_S3_REGION = "us-east-1"
    settings.DNALINUX_S3_ACCESS_KEY_ID = "AKIATEST"
    settings.DNALINUX_S3_SECRET_ACCESS_KEY = "mount-secret-value"
    settings.DNALINUX_S3_RCLONE_BINARY = str(script)


def test_mount_manager_mounts_child_and_writes_status(
    settings, workspace, workspace_root, tmp_path, mount_sim
):
    calls = tmp_path / "rclone-calls.txt"
    script = _write_script(
        tmp_path / "rclone-sleep",
        f'echo "$@" >> "{calls}"\nexec sleep 30\n',
    )
    _configure(settings, tmp_path, script)
    manager = s3_mounts.S3MountManager()
    try:
        manager.reconcile_once()
        directory = workspace.directory_name
        assert directory in manager.children
        status = manager._statuses[directory]
        assert status["state"] == "mounting"
        assert status["remote"] == f"test-bucket/team/{directory}"
        child = manager.children[directory]
        assert child.process.poll() is None
        args = _wait_lines(calls, 1)[0]
        assert f"dnalinux:test-bucket/team/{directory}" in args
        assert "--allow-other" in args
        assert "--file-perms 0666" in args
        assert "--dir-perms 0777" in args
        assert "--config" in args
        assert "mount-secret-value" not in args
        conf = Path(settings.DNALINUX_S3_STATE_DIR) / "rclone.conf"
        assert stat.S_IMODE(conf.stat().st_mode) == 0o600
        assert "mount-secret-value" in conf.read_text()

        mount_sim["mounted"] = True
        manager.reconcile_once()
        status = manager._statuses[directory]
        assert status["state"] == "mounted"
        assert status["pid"] == child.process.pid
        status_file = Path(settings.DNALINUX_S3_STATE_DIR) / "mounts.json"
        assert stat.S_IMODE(status_file.stat().st_mode) == 0o600
        raw = status_file.read_text()
        assert "mount-secret-value" not in raw
        assert "AKIATEST" not in raw
        payload = json.loads(raw)
        assert payload["mounts"][0]["state"] == "mounted"
        assert payload["config"]["credential_mode"] == "env_keys"
    finally:
        manager.shutdown()
    assert manager.children == {}
    assert mount_sim["mounted"] is False


def test_mount_manager_remounts_on_config_change(
    settings, workspace, workspace_root, tmp_path, mount_sim
):
    calls = tmp_path / "rclone-calls.txt"
    script = _write_script(
        tmp_path / "rclone-sleep",
        f'echo "$@" >> "{calls}"\nexec sleep 30\n',
    )
    _configure(settings, tmp_path, script)
    manager = s3_mounts.S3MountManager()
    try:
        manager.reconcile_once()
        directory = workspace.directory_name
        assert len(_wait_lines(calls, 1)) == 1
        mount_sim["mounted"] = True
        manager.reconcile_once()
        first_pid = manager.children[directory].process.pid
        assert manager._statuses[directory]["state"] == "mounted"

        settings.DNALINUX_S3_BUCKET = "bucket-two"
        manager.reconcile_once()
        second_pid = manager.children[directory].process.pid
        assert second_pid != first_pid
        assert manager._statuses[directory]["state"] == "mounting"
        mount_sim["mounted"] = True
        manager.reconcile_once()
        status = manager._statuses[directory]
        assert status["state"] == "mounted"
        assert status["remote"] == f"bucket-two/team/{directory}"
        lines = _wait_lines(calls, 2)
        assert len(lines) == 2
        assert any("dnalinux:bucket-two/team/" in line for line in lines)
    finally:
        manager.shutdown()


def test_mount_manager_reports_failure_and_backs_off(
    settings, workspace, workspace_root, tmp_path, mount_sim
):
    calls = tmp_path / "rclone-calls.txt"
    script = _write_script(
        tmp_path / "rclone-fail",
        f'echo "$@" >> "{calls}"\ncat "$2"\nexit 1\n',
    )
    _configure(settings, tmp_path, script)
    manager = s3_mounts.S3MountManager()
    try:
        manager.reconcile_once()
        directory = workspace.directory_name
        manager.children[directory].process.wait(timeout=5)
        manager.reconcile_once()
        status = manager._statuses[directory]
        assert status["state"] == "error"
        assert "rclone mount exited with code 1" in status["error"]
        assert "mount-secret-value" not in status["error"]
        assert "***" in status["error"]
        assert directory not in manager.children
        manager.reconcile_once()
        assert len(calls.read_text().splitlines()) == 1
    finally:
        manager.shutdown()


def test_mount_manager_stops_on_marker_disable_and_removal(
    settings, workspace, workspace_root, tmp_path, mount_sim
):
    calls = tmp_path / "rclone-calls.txt"
    script = _write_script(
        tmp_path / "rclone-sleep",
        f'echo "$@" >> "{calls}"\nexec sleep 30\n',
    )
    _configure(settings, tmp_path, script)
    manager = s3_mounts.S3MountManager()
    try:
        manager.reconcile_once()
        directory = workspace.directory_name
        mount_sim["mounted"] = True
        manager.reconcile_once()
        assert manager._statuses[directory]["state"] == "mounted"

        marker = path_services.s3_stop_marker_path(workspace)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("deleting\n")
        manager.reconcile_once()
        assert manager._statuses[directory]["state"] == "stopped"
        assert directory not in manager.children
        assert mount_sim["unmounted"]
        marker.unlink()

        # With the marker gone it mounts again.
        mount_sim["mounted"] = False
        manager.reconcile_once()
        assert directory in manager.children

        # Disabling S3 stops the mount and reports disabled.
        settings.DNALINUX_S3_ENABLED = False
        manager.reconcile_once()
        assert manager._statuses[directory]["state"] == "disabled"
        assert directory not in manager.children
    finally:
        manager.shutdown()


def test_mount_manager_refuses_non_empty_mountpoint(
    settings, workspace, workspace_root, tmp_path, mount_sim
):
    script = _write_script(
        tmp_path / "rclone-sleep", 'exec sleep 30\n'
    )
    _configure(settings, tmp_path, script)
    s3_dir = path_services.s3_mount_path(workspace)
    s3_dir.mkdir(exist_ok=True)
    (s3_dir / "local.txt").write_text("not an S3 file")
    manager = s3_mounts.S3MountManager()
    try:
        manager.reconcile_once()
        assert workspace.directory_name not in manager.children
        status = manager._statuses[workspace.directory_name]
        assert status["state"] == "error"
        assert "not empty" in status["error"]
    finally:
        manager.shutdown()


def test_mount_argv_with_iam_role_contains_no_keys(
    settings, workspace, workspace_root, tmp_path
):
    settings.DNALINUX_S3_ENABLED = True
    settings.DNALINUX_S3_BUCKET = "bucket"
    settings.DNALINUX_S3_RCLONE_BINARY = "rclone"
    config = load_config()
    argv = s3_mounts.mount_argv(
        config, workspace, path_services.s3_mount_path(workspace)
    )
    joined = " ".join(argv)
    assert "access_key_id" not in joined
    assert "secret_access_key" not in joined
    assert "dnalinux:bucket/" in joined
    s3_mounts._ensure_rclone_config(config)
    assert "env_auth = true" in config.rclone_config_path.read_text()


@pytest.fixture
def dead_mount(settings, workspace, workspace_root, tmp_path, monkeypatch):
    """Make ``s3/`` fail like a FUSE mount whose process is gone.

    It works again once the fake fusermount runs. Call the fixture to break it.
    """
    mount_dir = path_services.s3_mount_path(workspace)
    mount_dir.mkdir(exist_ok=True)
    flag = tmp_path / "dead"
    settings.DNALINUX_S3_FUSERMOUNT_BINARY = str(
        _write_script(tmp_path / "fake-fusermount", f'rm -f "{flag}"\n')
    )

    def failing(real):
        def call(path, *args, **kwargs):
            if isinstance(path, (str, os.PathLike)) and os.fspath(path) == str(mount_dir):
                try:
                    real(flag)
                except FileNotFoundError:
                    pass
                else:
                    raise OSError(errno.ENOTCONN, os.strerror(errno.ENOTCONN), str(path))
            return real(path, *args, **kwargs)

        return call

    monkeypatch.setattr(os, "stat", failing(os.stat))
    monkeypatch.setattr(os, "lstat", failing(os.lstat))
    return lambda: flag.write_text("")


def test_dead_mount_is_not_usable_but_can_be_released(workspace, dead_mount):
    assert not path_services.has_s3_mount(workspace)

    dead_mount()
    assert not path_services.is_s3_mounted(workspace)
    assert path_services.has_s3_mount(workspace)

    path_services.unmount_s3_mount(workspace)
    assert not path_services.has_s3_mount(workspace)


def test_mount_manager_replaces_a_dead_mount_left_by_a_restart(
    settings, workspace, tmp_path, dead_mount
):
    _configure(settings, tmp_path, _write_script(tmp_path / "rclone", "exec sleep 30\n"))
    dead_mount()
    manager = s3_mounts.S3MountManager()
    try:
        manager.reconcile_once()
        status = manager._statuses[workspace.directory_name]
        assert (status["state"], status["error"]) == ("mounting", "")
        assert workspace.directory_name in manager.children
    finally:
        manager.shutdown()


def test_mount_manager_releases_a_mount_that_dies_while_stopping(
    settings, workspace, tmp_path, dead_mount
):
    _configure(settings, tmp_path, _write_script(tmp_path / "rclone", "exec sleep 30\n"))
    manager = s3_mounts.S3MountManager()
    try:
        manager.reconcile_once()
        assert workspace.directory_name in manager.children
        dead_mount()
    finally:
        manager.shutdown()
    assert not path_services.has_s3_mount(workspace)


def test_delete_workspace_releases_a_dead_mount(workspace, dead_mount):
    root = path_services.workspace_root(workspace)
    dead_mount()
    path_services.delete_workspace_tree(workspace)
    assert not path_services.has_s3_mount(workspace)
    assert not root.exists()
