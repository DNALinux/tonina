import json
import stat
from pathlib import Path

import pytest

from apps.s3 import config as s3_config

pytestmark = pytest.mark.django_db


def _write_script(path: Path, body: str) -> Path:
    path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def test_env_defaults_and_iam_role_config(settings, workspace_root):
    settings.DNALINUX_S3_ENABLED = True
    settings.DNALINUX_S3_BUCKET = "env-bucket"
    settings.DNALINUX_S3_PREFIX = "team/pipeline/"
    settings.DNALINUX_S3_REGION = "us-east-1"
    config = s3_config.load_config()
    assert config.enabled is True
    assert config.bucket == "env-bucket"
    assert config.prefix == "team/pipeline"
    assert config.credential_mode == "iam_role"
    assert config.secret_configured is False
    assert config.ready is True
    text = s3_config.rclone_config_text(config)
    assert "env_auth = true" in text
    assert "access_key_id" not in text
    assert "secret_access_key" not in text
    assert "provider = AWS" in text

    path = s3_config.write_rclone_config(config)
    assert path == Path(settings.DNALINUX_S3_STATE_DIR) / "rclone.conf"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(Path(settings.DNALINUX_S3_STATE_DIR).stat().st_mode) == 0o700


def test_ui_overrides_precedence_secret_redaction_and_reset(
    auth_client, settings, workspace_root
):
    settings.DNALINUX_S3_BUCKET = "env-bucket"
    settings.DNALINUX_S3_PREFIX = "env-prefix"
    settings.DNALINUX_S3_REGION = "us-east-1"

    response = auth_client.patch(
        "/api/v1/s3/settings/",
        {
            "enabled": True,
            "bucket": "ui-bucket",
            "prefix": "team/data",
            "region": "eu-west-1",
            "endpoint_url": "https://s3.example.test/",
            "access_key_id": "AKIAUITEST",
            "secret_access_key": "ui-secret-value-123",
            "force_path_style": True,
        },
        format="json",
    )
    assert response.status_code == 200, response.data
    data = response.data
    assert data["bucket"] == "ui-bucket"
    assert data["prefix"] == "team/data"
    assert data["endpoint_url"] == "https://s3.example.test"
    assert data["access_key_id"] == "AKIAUITEST"
    assert data["secret_configured"] is True
    assert data["credential_mode"] == "ui_keys"
    assert data["source"] == "ui"
    assert "secret_access_key" not in data
    assert "ui-secret-value-123" not in json.dumps(data)

    state_file = Path(settings.DNALINUX_S3_STATE_DIR) / "s3-settings.json"
    assert stat.S_IMODE(state_file.stat().st_mode) == 0o600
    stored = json.loads(state_file.read_text())
    assert stored["secret_access_key"] == "ui-secret-value-123"

    rclone_conf = Path(settings.DNALINUX_S3_STATE_DIR) / "rclone.conf"
    assert stat.S_IMODE(rclone_conf.stat().st_mode) == 0o600
    text = rclone_conf.read_text()
    assert "provider = Other" in text
    assert "endpoint = https://s3.example.test" in text
    assert "force_path_style = true" in text
    assert "access_key_id = AKIAUITEST" in text
    assert "env_auth = false" in text

    # Blank secret keeps the existing stored secret.
    response = auth_client.patch(
        "/api/v1/s3/settings/",
        {"bucket": "ui-bucket-2", "secret_access_key": ""},
        format="json",
    )
    assert response.status_code == 200
    assert response.data["secret_configured"] is True
    assert s3_config.load_config().secret_access_key == "ui-secret-value-123"

    # Clearing UI keys falls back to the environment keys.
    settings.DNALINUX_S3_ACCESS_KEY_ID = "AKIAENV"
    settings.DNALINUX_S3_SECRET_ACCESS_KEY = "env-secret-value"
    response = auth_client.patch(
        "/api/v1/s3/settings/", {"clear_keys": True}, format="json"
    )
    assert response.status_code == 200
    assert response.data["credential_mode"] == "env_keys"
    assert response.data["access_key_id"] == "AKIAENV"
    assert response.data["secret_configured"] is True

    # Resetting removes all UI overrides and returns to environment defaults.
    response = auth_client.delete("/api/v1/s3/settings/")
    assert response.status_code == 200
    assert response.data["source"] == "env"
    assert response.data["override_fields"] == []
    assert response.data["bucket"] == "env-bucket"
    assert response.data["prefix"] == "env-prefix"
    assert response.data["credential_mode"] == "env_keys"
    assert not state_file.exists()


def test_clear_keys_without_env_keys_uses_iam_role(auth_client, settings, workspace_root):
    response = auth_client.patch(
        "/api/v1/s3/settings/",
        {
            "enabled": True,
            "bucket": "ui-bucket",
            "access_key_id": "AKIAUI",
            "secret_access_key": "ui-secret",
        },
        format="json",
    )
    assert response.status_code == 200
    assert response.data["credential_mode"] == "ui_keys"
    response = auth_client.patch(
        "/api/v1/s3/settings/", {"clear_keys": True}, format="json"
    )
    assert response.status_code == 200
    assert response.data["credential_mode"] == "iam_role"
    assert response.data["secret_configured"] is False
    text = (
        Path(settings.DNALINUX_S3_STATE_DIR) / "rclone.conf"
    ).read_text()
    assert "env_auth = true" in text
    assert "access_key_id" not in text


def test_invalid_s3_settings_rejected(auth_client, workspace_root):
    for payload in (
        {"bucket": "bad bucket name"},
        {"prefix": "../escape"},
        {"prefix": "a//b"},
        {"endpoint_url": "ftp://example.test"},
        {"endpoint_url": "https://user:pass@example.test"},
        {"enabled": True, "bucket": ""},
        {"access_key_id": "only-key"},
    ):
        response = auth_client.patch(
            "/api/v1/s3/settings/", payload, format="json"
        )
        assert response.status_code == 400, (payload, response.data)


def test_s3_endpoints_require_authentication(api_client):
    for path in (
        "/api/v1/s3/settings/",
        "/api/v1/s3/status/",
    ):
        response = api_client.get(path)
        assert response.status_code in (401, 403)


def test_connection_test_uses_temp_config_and_sanitizes_errors(
    auth_client, settings, workspace_root, tmp_path
):
    settings.DNALINUX_S3_ENABLED = True
    settings.DNALINUX_S3_BUCKET = "test-bucket"
    settings.DNALINUX_S3_ACCESS_KEY_ID = "AKIATEST"
    settings.DNALINUX_S3_SECRET_ACCESS_KEY = "super-secret-value"
    calls = tmp_path / "calls.txt"
    script = _write_script(
        tmp_path / "fake-rclone",
        f'echo "$@" >> "{calls}"\n'
        'echo "secret: super-secret-value"\n'
        "exit 1\n",
    )
    settings.DNALINUX_S3_RCLONE_BINARY = str(script)
    response = auth_client.post("/api/v1/s3/test/", {}, format="json")
    assert response.status_code == 400
    message = json.dumps(response.data)
    assert "super-secret-value" not in message
    assert "AKIATEST" not in message
    called = calls.read_text()
    assert "lsd" in called
    assert "dnalinux:test-bucket" in called

    ok_script = _write_script(
        tmp_path / "fake-rclone-ok", 'echo "test-bucket"\nexit 0\n'
    )
    settings.DNALINUX_S3_RCLONE_BINARY = str(ok_script)
    response = auth_client.post(
        "/api/v1/s3/test/",
        {"bucket": "other-bucket"},
        format="json",
    )
    assert response.status_code == 200
    assert response.data["ok"] is True
    assert response.data["bucket"] == "other-bucket"


def test_status_endpoint_reports_mounts_without_secrets(
    auth_client, settings, workspace, workspace_root
):
    settings.DNALINUX_S3_ENABLED = True
    settings.DNALINUX_S3_BUCKET = "bucket"
    settings.DNALINUX_S3_SECRET_ACCESS_KEY = "hidden-secret"
    response = auth_client.get("/api/v1/s3/status/")
    assert response.status_code == 200
    data = response.data
    assert data["manager_running"] is False
    assert data["config"]["bucket"] == "bucket"
    assert "hidden-secret" not in json.dumps(data)
    assert len(data["mounts"]) == 1
    mount = data["mounts"][0]
    assert mount["workspace_id"] == str(workspace.id)
    assert mount["state"] == "stopped"
    assert mount["mounted"] is False
