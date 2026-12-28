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

ANTHROPIC_PROVIDER = "anthropic"
OLLAMA_PROVIDER = "ollama-launch"
ANTHROPIC_ENV_KEY = "DNALINUX_ANTHROPIC_API_KEY"
ANTHROPIC_MODELS_URL = "https://api.anthropic.com/v1/models"
ANTHROPIC_VERSION = "2023-06-01"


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


# --- .env helpers for Anthropic key ----------------------------------------


def _env_path() -> Path:
    return Path(getattr(settings, "DNALINUX_ENV_PATH", settings.BASE_DIR.parent / ".env")).expanduser()


def _read_anthropic_key() -> str:
    """Return the stored Anthropic API key from .env or env var, or empty string."""
    # Prefer file content, fall back to process env (useful in tests).
    path = _env_path()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        if key.strip() == ANTHROPIC_ENV_KEY:
            return value.strip()
    # Fallback to settings (populated from process env via DOTENV)
    return str(getattr(settings, "DNALINUX_ANTHROPIC_API_KEY", "") or "").strip()


def _validate_api_key(raw) -> str:
    if not isinstance(raw, str):
        raise ModelConfigurationError("invalid_api_key", "API key must be a string.")
    value = raw.strip()
    if not value:
        raise ModelConfigurationError("invalid_api_key", "API key is required.")
    if len(value) > 500 or any(ord(ch) < 32 for ch in value):
        raise ModelConfigurationError("invalid_api_key", "API key is not valid.")
    return value


def _write_env_key(value: str) -> None:
    path = _env_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
    except OSError:
        existing = ""
    lines = existing.splitlines()
    found = False
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            new_lines.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key == ANTHROPIC_ENV_KEY:
            if not found:
                new_lines.append(f"{ANTHROPIC_ENV_KEY}={value}")
                found = True
            # drop duplicate occurrences
        else:
            new_lines.append(line)
    if not found:
        new_lines.append(f"{ANTHROPIC_ENV_KEY}={value}")
    text = "\n".join(new_lines) + "\n"
    # atomic write with 0600
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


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


def _collect_providers(config: dict) -> dict:
    """Return normalized providers dict: name -> {name, models, default_model, api}."""
    providers = config.get("providers")
    if not isinstance(providers, dict):
        return {}
    result: dict[str, dict] = {}
    for pname, pcfg in providers.items():
        if not isinstance(pname, str) or not isinstance(pcfg, dict):
            continue
        models: list[str] = []
        for item in pcfg.get("models") or []:
            if not isinstance(item, str):
                continue
            cand = item.strip()
            if cand and cand not in models:
                models.append(cand)
        # canonical display name
        display = pcfg.get("name")
        if not isinstance(display, str) or not display.strip():
            display = pname
        result[pname] = {
            "name": display.strip(),
            "models": sorted(models, key=str.lower),
            "default_model": str(pcfg.get("default_model") or "").strip(),
            "api": str(pcfg.get("api") or "").strip(),
        }
    return result


def _config_model_info(config: dict) -> dict:
    model_cfg = config.get("model")
    if not isinstance(model_cfg, dict):
        model_cfg = {}
    providers_raw = config.get("providers")
    if not isinstance(providers_raw, dict):
        providers_raw = {}
    provider = str(model_cfg.get("provider") or "").strip()
    provider_cfg = providers_raw.get(provider)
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

    # Full providers map for frontend
    collected = _collect_providers(config)

    reason = None
    if not provider:
        reason = "No Hermes model provider is configured."
    elif not models:
        reason = "No models are configured for the Hermes provider."

    anthropic_configured = bool(_read_anthropic_key())

    return {
        "provider": provider or None,
        "current": current or None,
        "models": models,
        "providers": collected,
        "anthropic_key_configured": anthropic_configured,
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
            "providers": {},
            "anthropic_key_configured": bool(_read_anthropic_key()),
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


def _resolve_provider(config: dict, model: str, explicit_provider: str | None) -> str:
    providers = _collect_providers(config)
    if explicit_provider:
        p = explicit_provider.strip()
        if p not in providers:
            raise ModelConfigurationError(
                "invalid_model", f"Provider {p!r} is not configured."
            )
        if model not in providers[p]["models"]:
            raise ModelConfigurationError(
                "invalid_model",
                f"Model {model!r} is not in the configured provider model list.",
            )
        return p
    # Infer from providers
    candidates = [pname for pname, pinfo in providers.items() if model in pinfo["models"]]
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) == 0:
        raise ModelConfigurationError(
            "invalid_model",
            f"Model {model!r} is not in the configured provider model list.",
        )
    raise ModelConfigurationError(
        "invalid_model",
        f"Model {model!r} is available from multiple providers; specify provider.",
    )


def fetch_anthropic_models(api_key: str | None = None, *, timeout: float = 10.0) -> list[str]:
    """Fetch model IDs from Anthropic's /v1/models endpoint."""
    key = (api_key if api_key is not None else _read_anthropic_key()).strip()
    if not key:
        raise ModelConfigurationError(
            "missing_api_key",
            "An Anthropic API key is required to refresh models.",
        )
    headers = {
        "x-api-key": key,
        "anthropic-version": ANTHROPIC_VERSION,
    }
    models: list[str] = []
    seen: set[str] = set()
    after_id: str | None = None
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            for _ in range(20):
                params: dict[str, object] = {"limit": 1000}
                if after_id:
                    params["after_id"] = after_id
                response = client.get(
                    ANTHROPIC_MODELS_URL, headers=headers, params=params
                )
                if response.status_code in {401, 403}:
                    raise ModelConfigurationError(
                        "anthropic_auth_failed",
                        f"Anthropic rejected the API key while listing models (HTTP {response.status_code}).",
                        status_code=400,
                    )
                if response.status_code >= 400:
                    raise ModelConfigurationError(
                        "anthropic_models_failed",
                        f"Anthropic model list returned HTTP {response.status_code}.",
                        status_code=502,
                    )
                payload = response.json()
                for item in payload.get("data") or []:
                    if not isinstance(item, dict):
                        continue
                    model_id = str(item.get("id") or "").strip()
                    lifecycle = str(item.get("lifecycle") or "").strip().lower()
                    if (
                        model_id
                        and lifecycle != "retired"
                        and model_id not in seen
                    ):
                        seen.add(model_id)
                        models.append(model_id)
                if not payload.get("has_more") or not payload.get("last_id"):
                    break
                after_id = str(payload.get("last_id"))
    except ModelConfigurationError:
        raise
    except Exception as exc:  # noqa: BLE001 - upstream failure is reported without secrets
        raise ModelConfigurationError(
            "anthropic_models_failed",
            f"Could not reach Anthropic's model list: {type(exc).__name__}.",
            status_code=502,
        ) from exc
    if not models:
        raise ModelConfigurationError(
            "anthropic_models_failed",
            "Anthropic returned no available models.",
            status_code=502,
        )
    return models


def _apply_anthropic_models(config: dict, models: list[str]) -> dict:
    providers = config.setdefault("providers", {})
    if not isinstance(providers, dict):
        providers = {}
        config["providers"] = providers
    provider_cfg = providers.get(ANTHROPIC_PROVIDER)
    if not isinstance(provider_cfg, dict):
        provider_cfg = {}
        providers[ANTHROPIC_PROVIDER] = provider_cfg
    ordered: list[str] = []
    for item in models:
        model_id = str(item or "").strip()
        if model_id and model_id not in ordered:
            ordered.append(model_id)
    current = str((config.get("model") or {}).get("default") or "").strip()
    if current and current.startswith("claude-") and current not in ordered:
        ordered.append(current)
    if ordered:
        provider_cfg["models"] = ordered
        if provider_cfg.get("default_model") not in ordered:
            provider_cfg["default_model"] = ordered[0]
    return provider_cfg


def _write_config_update(config: dict, *, backup: bool = True) -> None:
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
    new_text = yaml.safe_dump(config, sort_keys=False, allow_unicode=True)
    if backup:
        _write_atomic(path.with_name(path.name + ".bak"), raw, 0o600)
    _write_atomic(path, new_text, mode)


def refresh_anthropic_models() -> dict:
    """Fetch the current Anthropic model list and persist it in Hermes config."""
    with _MODEL_CHANGE_LOCK:
        models = fetch_anthropic_models()
        config = _load_config()
        updated = copy.deepcopy(config)
        _apply_anthropic_models(updated, models)
        _write_config_update(updated)
        info = _config_model_info(updated)
        info["providers"][ANTHROPIC_PROVIDER]["models"] = sorted(
            updated["providers"][ANTHROPIC_PROVIDER]["models"], key=str.lower
        )
        return info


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


def change_model(requested_model, provider=None, api_key=None) -> dict:
    model = _normalize_model(requested_model)

    with _MODEL_CHANGE_LOCK:
        # Persist api_key if provided (inside lock for atomicity)
        new_key_supplied = False
        if api_key is not None:
            if isinstance(api_key, str) and api_key.strip() != "":
                validated = _validate_api_key(api_key)
                _write_env_key(validated)
                new_key_supplied = True
            elif isinstance(api_key, str) and api_key.strip() == "":
                pass
        config = _load_config()
        info = _config_model_info(config)
        if not info["can_change"]:
            raise ModelConfigurationError(
                "config_unavailable", info["reason"] or "Model is not configurable.", status_code=503
            )

        # Resolve target provider
        explicit_provider = None
        if provider is not None:
            if not isinstance(provider, str) or not provider.strip():
                raise ModelConfigurationError("invalid_model", "provider must be a string.")
            explicit_provider = provider.strip()
        target_provider = _resolve_provider(config, model, explicit_provider)

        # Check active chat turn
        if _active_chat_turn():
            raise ModelConfigurationError(
                "chat_busy",
                "A chat response is currently running; wait for it to finish before changing the model.",
                status_code=409,
            )
        # No-op if same model and same provider and no credential update
        if (
            model == info["current"]
            and target_provider == info["provider"]
            and not new_key_supplied
        ):
            return {**info, "changed": False}

        # Provider-specific validation
        if target_provider == OLLAMA_PROVIDER:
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
        elif target_provider == ANTHROPIC_PROVIDER:
            key = _read_anthropic_key()
            if not key:
                raise ModelConfigurationError(
                    "missing_api_key",
                    "An Anthropic API key is required. Provide it in the model settings.",
                )
            refreshed_models = None
            if info["provider"] != ANTHROPIC_PROVIDER or new_key_supplied:
                try:
                    refreshed_models = fetch_anthropic_models(key)
                except ModelConfigurationError:
                    # Model switching should still work offline; the explicit
                    # refresh action reports upstream errors to the user.
                    refreshed_models = None
        else:
            # Generic: at least ensure model in provider list (already validated)
            pass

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
        updated["model"]["provider"] = target_provider

        # Update provider default_model
        providers = updated.get("providers")
        if not isinstance(providers, dict):
            providers = {}
            updated["providers"] = providers
        provider_cfg = providers.get(target_provider)
        if not isinstance(provider_cfg, dict):
            provider_cfg = {}
            providers[target_provider] = provider_cfg
        provider_cfg["default_model"] = model

        # Update model-level api_key and base_url for the target provider.
        if target_provider == ANTHROPIC_PROVIDER:
            anthropic_key = _read_anthropic_key()
            updated["model"]["api_key"] = anthropic_key
            # Hermes treats a ``providers.anthropic`` block as its own custom provider
            # entry and reads the credential from that entry (missing inline key
            # falls back to the keyless ``no-key-required`` placeholder).
            provider_cfg["api_key"] = anthropic_key
            if refreshed_models:
                _apply_anthropic_models(updated, refreshed_models)
                # _apply may replace provider_cfg reference; re-read it
                provider_cfg = updated["providers"][ANTHROPIC_PROVIDER]
                provider_cfg["api_key"] = anthropic_key
                provider_cfg["default_model"] = model
            # Use provider api as base_url
            api_url = provider_cfg.get("api") or "https://api.anthropic.com"
            updated["model"]["base_url"] = api_url
        elif target_provider == OLLAMA_PROVIDER:
            # Preserve existing api_key or set Ollama api placeholder
            ollama_api = provider_cfg.get("api") or "http://127.0.0.1:11434/v1"
            updated["model"]["base_url"] = ollama_api
            # Keep existing api_key if present; otherwise leave as is
            # Do not clear Anthropic key from .env.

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

        # Return fresh info with current updated
        fresh_info = _config_model_info(updated)
        # Ensure current reflects the new model even if helper miscomputes
        fresh_info["current"] = model
        fresh_info["provider"] = target_provider
        return {**fresh_info, "changed": True}
