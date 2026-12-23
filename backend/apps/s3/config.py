"""Effective S3 configuration, credential storage, and rclone config generation.

Environment variables provide defaults. UI overrides are stored in a mode-0600
JSON state file (never in the database); the secret key is write-only through
the API and is never logged or returned.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from django.conf import settings

REMOTE_NAME = "dnalinux"
SETTINGS_FILENAME = "s3-settings.json"
RCLONE_CONFIG_FILENAME = "rclone.conf"

OVERRIDE_FIELDS = (
    "enabled",
    "bucket",
    "prefix",
    "region",
    "endpoint_url",
    "access_key_id",
    "secret_access_key",
    "force_path_style",
)
_SECRET_FIELDS = {"access_key_id", "secret_access_key"}

_BUCKET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")
_REGION_RE = re.compile(r"^[A-Za-z0-9-]{0,64}$")
_PREFIX_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SAFE_TEXT_RE = re.compile(r"^[^\x00-\x1f\x7f]*$")
_VFS_CACHE_MODES = {"off", "minimal", "writes", "full"}


class S3ConfigError(ValueError):
    """Invalid S3 configuration supplied by the user or environment."""


class S3ConnectionError(RuntimeError):
    """The S3 endpoint or bucket could not be reached with the effective config."""


@dataclass(frozen=True)
class S3Config:
    enabled: bool
    bucket: str
    prefix: str
    region: str
    endpoint_url: str
    access_key_id: str
    secret_access_key: str
    force_path_style: bool
    credential_mode: str
    override_fields: tuple[str, ...]
    state_dir: Path
    rclone_binary: str
    fusermount_binary: str
    vfs_cache_mode: str
    vfs_cache_max_size: str

    @property
    def secret_configured(self) -> bool:
        return bool(self.secret_access_key)

    @property
    def errors(self) -> list[str]:
        return config_errors(self)

    @property
    def ready(self) -> bool:
        return self.enabled and not self.errors

    @property
    def settings_path(self) -> Path:
        return self.state_dir / SETTINGS_FILENAME

    @property
    def rclone_config_path(self) -> Path:
        return self.state_dir / RCLONE_CONFIG_FILENAME

    def public_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "bucket": self.bucket,
            "prefix": self.prefix,
            "region": self.region,
            "endpoint_url": self.endpoint_url,
            "access_key_id": self.access_key_id,
            "secret_configured": self.secret_configured,
            "credential_mode": self.credential_mode,
            "force_path_style": self.force_path_style,
            "source": "ui" if self.override_fields else "env",
            "override_fields": list(self.override_fields),
            "ready": self.ready,
            "errors": self.errors,
            "vfs_cache_mode": self.vfs_cache_mode,
            "vfs_cache_max_size": self.vfs_cache_max_size,
        }


def state_dir() -> Path:
    return Path(settings.DNALINUX_S3_STATE_DIR).expanduser()


def _ensure_state_dir() -> Path:
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    return directory


def _atomic_write(path: Path, text: str, mode: int = 0o600) -> None:
    directory = _ensure_state_dir()
    fd, tmp_name = tempfile.mkstemp(
        dir=directory, prefix=f".{path.name}.", suffix=".tmp"
    )
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        os.chmod(path, mode)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def normalize_prefix(raw: str) -> str:
    raw = str(raw or "")
    if not _SAFE_TEXT_RE.fullmatch(raw):
        raise S3ConfigError("Prefix contains control characters.")
    value = raw.strip().strip("/")
    if not value:
        return ""
    if len(value) > 512:
        raise S3ConfigError("Prefix is too long.")
    segments = value.split("/")
    for segment in segments:
        if segment in {"", ".", ".."} or not _PREFIX_SEGMENT_RE.fullmatch(segment):
            raise S3ConfigError(
                "Prefix must be slash-separated letters, digits, dot, underscore, or hyphen."
            )
    return "/".join(segments)


def validate_bucket(value: str) -> str:
    value = str(value or "").strip()
    if not value:
        return ""
    if not _BUCKET_RE.fullmatch(value):
        raise S3ConfigError(
            "Bucket must start with a letter or digit and contain only letters, "
            "digits, dot, underscore, or hyphen."
        )
    return value


def validate_region(value: str) -> str:
    value = str(value or "").strip()
    if not value:
        return ""
    if not _REGION_RE.fullmatch(value):
        raise S3ConfigError("Region contains invalid characters.")
    return value


def validate_endpoint_url(value: str) -> str:
    value = str(value or "").strip()
    if not value:
        return ""
    if len(value) > 512 or not _SAFE_TEXT_RE.fullmatch(value):
        raise S3ConfigError("Endpoint URL is invalid.")
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise S3ConfigError("Endpoint URL must be an http:// or https:// URL.")
    if parsed.username or parsed.password:
        raise S3ConfigError("Endpoint URL must not contain credentials.")
    return value.rstrip("/")


def validate_key_text(value: str, label: str) -> str:
    value = str(value or "")
    if len(value) > 1024 or not _SAFE_TEXT_RE.fullmatch(value):
        raise S3ConfigError(f"{label} is invalid.")
    return value


def _read_overrides() -> dict:
    path = state_dir() / SETTINGS_FILENAME
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    overrides: dict = {}
    for key in OVERRIDE_FIELDS:
        if key not in data:
            continue
        value = data[key]
        if key == "enabled" or key == "force_path_style":
            if isinstance(value, bool):
                overrides[key] = value
        elif isinstance(value, str):
            overrides[key] = value
    return overrides


def read_overrides() -> dict:
    """Return a sanitized copy of stored UI overrides (for tests/diagnostics)."""
    return dict(_read_overrides())


def _build_config(overrides: dict) -> S3Config:
    env = {
        "enabled": bool(settings.DNALINUX_S3_ENABLED),
        "bucket": str(settings.DNALINUX_S3_BUCKET or ""),
        "prefix": str(settings.DNALINUX_S3_PREFIX or ""),
        "region": str(settings.DNALINUX_S3_REGION or ""),
        "endpoint_url": str(settings.DNALINUX_S3_ENDPOINT_URL or ""),
        "access_key_id": str(settings.DNALINUX_S3_ACCESS_KEY_ID or ""),
        "secret_access_key": str(settings.DNALINUX_S3_SECRET_ACCESS_KEY or ""),
        "force_path_style": bool(settings.DNALINUX_S3_FORCE_PATH_STYLE),
    }
    merged = {**env, **overrides}
    prefix = str(merged.get("prefix") or "")
    try:
        prefix = normalize_prefix(prefix)
    except S3ConfigError:
        prefix = prefix.strip().strip("/")
    access_key_id = str(merged.get("access_key_id") or "")
    secret_access_key = str(merged.get("secret_access_key") or "")
    if access_key_id and secret_access_key:
        ui_keys = any(field in overrides for field in _SECRET_FIELDS)
        credential_mode = "ui_keys" if ui_keys else "env_keys"
    else:
        credential_mode = "iam_role"
    return S3Config(
        enabled=bool(merged.get("enabled")),
        bucket=str(merged.get("bucket") or "").strip(),
        prefix=prefix,
        region=str(merged.get("region") or "").strip(),
        endpoint_url=str(merged.get("endpoint_url") or "").strip(),
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        force_path_style=bool(merged.get("force_path_style")),
        credential_mode=credential_mode,
        override_fields=tuple(key for key in OVERRIDE_FIELDS if key in overrides),
        state_dir=state_dir(),
        rclone_binary=str(settings.DNALINUX_S3_RCLONE_BINARY or "rclone"),
        fusermount_binary=str(
            settings.DNALINUX_S3_FUSERMOUNT_BINARY or "fusermount3"
        ),
        vfs_cache_mode=str(settings.DNALINUX_S3_VFS_CACHE_MODE or "writes"),
        vfs_cache_max_size=str(settings.DNALINUX_S3_VFS_CACHE_MAX_SIZE or "10G"),
    )


def load_config() -> S3Config:
    return _build_config(_read_overrides())


def config_errors(config: S3Config) -> list[str]:
    errors: list[str] = []
    try:
        validate_bucket(config.bucket)
    except S3ConfigError as exc:
        errors.append(str(exc))
    if config.enabled and not config.bucket:
        errors.append("Bucket is required when S3 storage is enabled.")
    try:
        normalize_prefix(config.prefix)
    except S3ConfigError as exc:
        errors.append(str(exc))
    try:
        validate_region(config.region)
    except S3ConfigError as exc:
        errors.append(str(exc))
    try:
        validate_endpoint_url(config.endpoint_url)
    except S3ConfigError as exc:
        errors.append(str(exc))
    try:
        validate_key_text(config.access_key_id, "Access key ID")
        validate_key_text(config.secret_access_key, "Secret access key")
    except S3ConfigError as exc:
        errors.append(str(exc))
    if bool(config.access_key_id) != bool(config.secret_access_key):
        errors.append(
            "Provide both an access key ID and secret access key, or neither to "
            "use the EC2 instance role."
        )
    if config.vfs_cache_mode not in _VFS_CACHE_MODES:
        errors.append(
            "vfs_cache_mode must be one of: "
            + ", ".join(sorted(_VFS_CACHE_MODES))
            + "."
        )
    return errors


def validate_overrides_patch(patch: dict) -> dict:
    """Validate and normalize a user-supplied settings patch."""
    cleaned: dict = {}
    if "enabled" in patch:
        cleaned["enabled"] = bool(patch["enabled"])
    if "force_path_style" in patch:
        cleaned["force_path_style"] = bool(patch["force_path_style"])
    if "bucket" in patch:
        cleaned["bucket"] = validate_bucket(patch["bucket"])
    if "prefix" in patch:
        cleaned["prefix"] = normalize_prefix(patch["prefix"])
    if "region" in patch:
        cleaned["region"] = validate_region(patch["region"])
    if "endpoint_url" in patch:
        cleaned["endpoint_url"] = validate_endpoint_url(patch["endpoint_url"])
    if "access_key_id" in patch:
        cleaned["access_key_id"] = validate_key_text(
            patch["access_key_id"], "Access key ID"
        )
    if "secret_access_key" in patch and patch["secret_access_key"]:
        cleaned["secret_access_key"] = validate_key_text(
            patch["secret_access_key"], "Secret access key"
        )
    return cleaned


def _apply_patch_to_overrides(
    overrides: dict, patch: dict, clear_keys: bool
) -> dict:
    result = dict(overrides)
    cleaned = validate_overrides_patch(patch)
    if clear_keys:
        result.pop("access_key_id", None)
        result.pop("secret_access_key", None)
        cleaned = {
            key: value
            for key, value in cleaned.items()
            if key not in _SECRET_FIELDS
        }
    elif "access_key_id" in cleaned and not cleaned["access_key_id"]:
        # Clearing the access key field falls back to environment/IAM
        # credentials and drops any UI-only secret with it.
        result.pop("access_key_id", None)
        result.pop("secret_access_key", None)
        cleaned.pop("access_key_id", None)
    result.update(cleaned)
    return result


def preview_config(patch: dict, *, clear_keys: bool = False) -> S3Config:
    overrides = _apply_patch_to_overrides(_read_overrides(), patch, clear_keys)
    return _build_config(overrides)


def update_overrides(patch: dict, *, clear_keys: bool = False) -> S3Config:
    overrides = _apply_patch_to_overrides(_read_overrides(), patch, clear_keys)
    config = _build_config(overrides)
    errors = config_errors(config)
    if errors:
        raise S3ConfigError("; ".join(errors))
    _atomic_write(
        state_dir() / SETTINGS_FILENAME,
        json.dumps(overrides, indent=2, sort_keys=True) + "\n",
    )
    write_rclone_config(config)
    return config


def clear_overrides() -> S3Config:
    path = state_dir() / SETTINGS_FILENAME
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    config = load_config()
    if not config_errors(config):
        write_rclone_config(config)
    return config


def rclone_config_text(config: S3Config) -> str:
    provider = "Other" if config.endpoint_url else "AWS"
    lines = [
        f"[{REMOTE_NAME}]",
        "type = s3",
        f"provider = {provider}",
        "acl = private",
    ]
    if config.credential_mode == "iam_role":
        lines.append("env_auth = true")
    else:
        lines.extend(
            [
                "env_auth = false",
                f"access_key_id = {config.access_key_id}",
                f"secret_access_key = {config.secret_access_key}",
            ]
        )
    if config.region:
        lines.append(f"region = {config.region}")
    if config.endpoint_url:
        lines.append(f"endpoint = {config.endpoint_url}")
    lines.append(
        "force_path_style = " + ("true" if config.force_path_style else "false")
    )
    return "\n".join(lines) + "\n"


def write_rclone_config(config: S3Config) -> Path:
    path = config.rclone_config_path
    _atomic_write(path, rclone_config_text(config))
    return path


def config_fingerprint(config: S3Config) -> str:
    payload = "\0".join(
        [
            rclone_config_text(config),
            config.bucket,
            config.prefix,
            config.vfs_cache_mode,
            config.vfs_cache_max_size,
            config.rclone_binary,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def sanitize_text(text: str, config: S3Config | None = None) -> str:
    result = str(text or "")
    secrets = []
    if config is not None:
        secrets = [config.secret_access_key, config.access_key_id]
    else:
        secrets = [
            str(settings.DNALINUX_S3_SECRET_ACCESS_KEY or ""),
            str(settings.DNALINUX_S3_ACCESS_KEY_ID or ""),
        ]
        overrides = _read_overrides()
        secrets.extend(
            str(overrides.get(field) or "")
            for field in ("secret_access_key", "access_key_id")
        )
    for secret in secrets:
        if len(secret) >= 4 and secret in result:
            result = result.replace(secret, "***")
    return result


def workspace_remote_path(config: S3Config, workspace) -> str:
    directory = str(workspace.directory_name)
    if not re.fullmatch(r"[A-Za-z0-9._-]+", directory):
        raise S3ConfigError("Workspace directory name is not S3-safe.")
    parts = [config.bucket]
    if config.prefix:
        parts.append(config.prefix)
    parts.append(directory)
    return "/".join(parts)


def workspace_remote(config: S3Config, workspace) -> str:
    return f"{REMOTE_NAME}:{workspace_remote_path(config, workspace)}"


def test_connection(config: S3Config, *, timeout: int = 30) -> dict:
    errors = config_errors(config)
    if errors:
        raise S3ConfigError("; ".join(errors))
    if not config.bucket:
        raise S3ConfigError("Bucket is required.")
    with tempfile.TemporaryDirectory(prefix="dnalinux-s3-test-") as tmp:
        os.chmod(tmp, 0o700)
        conf_path = Path(tmp) / RCLONE_CONFIG_FILENAME
        fd = os.open(conf_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(rclone_config_text(config))
        argv = [
            config.rclone_binary,
            "--config",
            str(conf_path),
            "lsd",
            f"{REMOTE_NAME}:{config.bucket}",
        ]
        try:
            result = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise S3ConnectionError(
                f"rclone binary not found: {config.rclone_binary}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise S3ConnectionError("Connection test timed out.") from exc
        if result.returncode != 0:
            detail = sanitize_text(
                (result.stderr or result.stdout or "").strip(), config
            )
            raise S3ConnectionError(
                "S3 connection test failed."
                + (f": {detail[-500:]}" if detail else "")
            )
    return {"ok": True, "message": "Bucket is reachable.", "bucket": config.bucket}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
