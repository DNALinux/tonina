"""Read-only Hermes and Ollama status. No secrets or host paths are returned."""
import httpx
from django.conf import settings

from apps.agent.hermes import HermesClient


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
