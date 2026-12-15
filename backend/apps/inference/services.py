"""Read-only Hermes and Ollama status plus global model selection.

No secrets or host paths are returned from the status/model endpoints.
"""
import copy
import os
import shlex
import stat
import subprocess
import tempfile
import threading
import time
from datetime import timedelta
from pathlib import Path

import httpx
import yaml
from django.conf import settings
from django.utils import timezone

from apps.agent.hermes import HermesClient
from apps.agent.models import AgentRun

_MODEL_CHANGE_LOCK = threading.Lock()


class ModelConfigurationError(Exception):
    def __init__(self, code: str, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def ollama_status(model: str | None) -> dict:
    result = {
        "reachable": False,
        "version": None,
        "local_model": False,
        "served": False,
        "tool_calling": None,
        "model_kind": "unknown",
        "error": None,
    }
    try:
        with httpx.Client(timeout=5, trust_env=False) as client:
            version = client.get(f"{settings.OLLAMA_API_URL}/api/version")
            if version.status_code == 200:
                result["reachable"] = True
                result["version"] = version.json().get("version")

            local_names = set()
            tags = client.get(f"{settings.OLLAMA_API_URL}/api/tags")
            if tags.status_code == 200:
                local_names = {
                    entry.get("name") for entry in (tags.json().get("models") or [])
                }
            result["local_model"] = bool(model and model in local_names)

            if model:
                show = client.post(
                    f"{settings.OLLAMA_API_URL}/api/show", json={"model": model}
                )
                if show.status_code == 200:
                    payload = show.json()
                    capabilities = payload.get("capabilities") or []
                    result["served"] = True
                    result["tool_calling"] = "tools" in capabilities
                    if result["local_model"]:
                        result["model_kind"] = "local"
                    elif model.endswith(":cloud"):
                        result["model_kind"] = "ollama-hosted"
                    else:
                        result["model_kind"] = "remote-or-not-pulled"
                else:
                    result["error"] = f"Ollama /api/show returned HTTP {show.status_code}"
    except Exception as exc:  # noqa: BLE001 - short, sanitized reason
        result["error"] = type(exc).__name__
    return result


def inference_status() -> dict:
    hermes = HermesClient().status()
    model = hermes.get("model")
    ollama = ollama_status(model)

    ready = bool(hermes.get("configured") and hermes.get("reachable"))
    reason = None
    if not hermes.get("configured"):
        reason = "HERMES_API_SERVER_KEY is not configured."
    elif not hermes.get("reachable"):
        reason = "The Hermes API server is unreachable."

    return {
        "hermes": hermes,
        "ollama": ollama,
        "chat": {"ready": ready, "reason": reason},
    }


# --- global assistant model selection -------------------------------------


def _config_path() -> Path:
    return Path(settings.DNALINUX_HERMES_CONFIG_PATH).expanduser()


def _load_config() -> dict:
    path = _config_path()
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ModelConfigurationError(
            "config_unavailable",
            "The Hermes configuration file is not available.",
            status_code=503,
        ) from exc
    except yaml.YAMLError as exc:
        raise ModelConfigurationError(
            "config_unavailable",
            "The Hermes configuration file could not be parsed.",
            status_code=503,
        ) from exc
    if not isinstance(payload, dict):
        raise ModelConfigurationError(
            "config_unavailable",
            "The Hermes configuration file is not a valid mapping.",
            status_code=503,
        )
    return payload


def _config_model_info(config: dict) -> dict:
    model_cfg = config.get("model")
    if not isinstance(model_cfg, dict):
        model_cfg = {}
    providers = config.get("providers")
    if not isinstance(providers, dict):
        providers = {}
    provider = str(model_cfg.get("provider") or "").strip()
    provider_cfg = providers.get(provider)
    if not isinstance(provider_cfg, dict):
        provider_cfg = {}

    current = str(model_cfg.get("default") or provider_cfg.get("default_model") or "").strip()
    models: list[str] = []
    for item in provider_cfg.get("models") or []:
        if not isinstance(item, str):
            continue
        candidate = item.strip()
        if candidate and candidate not in models:
            models.append(candidate)
    if current and current not in models:
        models.append(current)
    models.sort(key=str.lower)

    reason = None
    if not provider:
        reason = "No Hermes model provider is configured."
    elif not models:
        reason = "No models are configured for the Hermes provider."
    return {
        "provider": provider or None,
        "current": current or None,
        "models": models,
        "can_change": reason is None,
        "reason": reason,
    }


def model_configuration() -> dict:
    try:
        config = _load_config()
    except ModelConfigurationError as exc:
        return {
            "provider": None,
            "current": None,
            "models": [],
            "can_change": False,
            "reason": exc.message,
        }
    return _config_model_info(config)


def _normalize_model(raw) -> str:
    if not isinstance(raw, str):
        raise ModelConfigurationError("invalid_model", "model must be a string.")
    model = raw.strip()
    if not model:
        raise ModelConfigurationError("invalid_model", "model is required.")
    if len(model) > 200 or any(ord(ch) < 32 for ch in model):
        raise ModelConfigurationError("invalid_model", "model is not a valid model name.")
    return model


def _active_chat_turn() -> bool:
    cutoff = timezone.now() - timedelta(minutes=10)
    return AgentRun.objects.filter(
        status=AgentRun.Status.RUNNING, started_at__gte=cutoff
    ).exists()


def _write_atomic(path: Path, text: str, mode: int) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def restart_hermes_gateway() -> None:
    command = shlex.split(settings.DNALINUX_HERMES_GATEWAY_RESTART_COMMAND)
    if not command:
        raise ModelConfigurationError(
            "restart_failed",
            "No Hermes gateway restart command is configured.",
            status_code=503,
        )
    env = os.environ.copy()
    env.setdefault("HOME", str(Path.home()))
    runtime_dir = Path(f"/run/user/{os.getuid()}")
    if runtime_dir.is_dir():
        env.setdefault("XDG_RUNTIME_DIR", str(runtime_dir))
        env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime_dir}/bus")
    try:
        completed = subprocess.run(
            command,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ModelConfigurationError(
            "restart_failed",
            "The Hermes gateway restart command could not be run.",
            status_code=502,
        ) from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        detail = detail.splitlines()[-1][:200] if detail else f"exit code {completed.returncode}"
        raise ModelConfigurationError(
            "restart_failed",
            f"The Hermes gateway restart failed: {detail}",
            status_code=502,
        )


def _wait_for_hermes_model(model: str) -> dict:
    deadline = time.monotonic() + float(settings.DNALINUX_HERMES_MODEL_CHANGE_TIMEOUT)
    last = None
    while True:
        last = HermesClient().status()
        if last.get("reachable") and last.get("model") == model:
            return last
        if time.monotonic() >= deadline:
            break
        time.sleep(0.5)
    reported = (last or {}).get("model")
    raise ModelConfigurationError(
        "model_not_applied",
        f"Hermes did not report the new model after restarting (reported {reported!r}, expected {model!r}).",
        status_code=502,
    )


def change_model(requested_model) -> dict:
    model = _normalize_model(requested_model)
    with _MODEL_CHANGE_LOCK:
        config = _load_config()
        info = _config_model_info(config)
        if not info["can_change"]:
            raise ModelConfigurationError(
                "config_unavailable", info["reason"] or "Model is not configurable.", status_code=503
            )
        if model not in info["models"]:
            raise ModelConfigurationError(
                "invalid_model",
                f"Model {model!r} is not in the configured provider model list.",
            )
        if _active_chat_turn():
            raise ModelConfigurationError(
                "chat_busy",
                "A chat response is currently running; wait for it to finish before changing the model.",
                status_code=409,
            )
        if model == info["current"]:
            return {**info, "changed": False}

        status = ollama_status(model)
        if not status.get("served"):
            detail = status.get("error") or "not served by Ollama"
            raise ModelConfigurationError(
                "model_unavailable",
                f"Model {model!r} is not available from Ollama ({detail}).",
            )
        if status.get("tool_calling") is False:
            raise ModelConfigurationError(
                "model_no_tools",
                f"Model {model!r} does not support tool calling.",
            )

        path = _config_path()
        try:
            raw = path.read_text(encoding="utf-8")
            mode = stat.S_IMODE(path.stat().st_mode)
        except OSError as exc:
            raise ModelConfigurationError(
                "config_unavailable",
                "The Hermes configuration file could not be read.",
                status_code=503,
            ) from exc

        updated = copy.deepcopy(config)
        if not isinstance(updated.get("model"), dict):
            updated["model"] = {}
        updated["model"]["default"] = model
        provider_cfg = updated["providers"][info["provider"]]
        if not isinstance(provider_cfg, dict):
            provider_cfg = {}
            updated["providers"][info["provider"]] = provider_cfg
        provider_cfg["default_model"] = model
        new_text = yaml.safe_dump(updated, sort_keys=False, allow_unicode=True)

        try:
            _write_atomic(path.with_name(path.name + ".bak"), raw, 0o600)
            _write_atomic(path, new_text, mode)
            restart_hermes_gateway()
            _wait_for_hermes_model(model)
        except Exception as exc:
            try:
                _write_atomic(path, raw, mode)
            except OSError:
                pass
            try:
                restart_hermes_gateway()
            except Exception:  # noqa: BLE001 - preserve the original failure
                pass
            if isinstance(exc, ModelConfigurationError):
                raise
            raise ModelConfigurationError(
                "model_change_failed",
                "The model change failed and the previous configuration was restored.",
                status_code=502,
            ) from exc

        return {**info, "current": model, "changed": True}
