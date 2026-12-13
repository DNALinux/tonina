"""Hermes API-server adapter.

The API server was selected in Phase 0. It is an OpenAI-compatible endpoint on
localhost authenticated with a bearer key. This module contains the only place
the key is used; callers receive normalized events and never see credentials.
"""
import json

import httpx
from django.conf import settings


class HermesError(Exception):
    """Raised when Hermes rejects a request or cannot be reached."""


class HermesClient:
    def __init__(self, base_url: str | None = None, key: str | None = None, timeout=None):
        self.base_url = (base_url or settings.HERMES_API_URL).rstrip("/")
        self.key = settings.HERMES_API_SERVER_KEY if key is None else key
        self.timeout = timeout if timeout is not None else settings.HERMES_REQUEST_TIMEOUT

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    # --- read-only status -------------------------------------------------

    def status(self) -> dict:
        """Return sanitized Hermes/provider status. Never returns the key."""
        result = {
            "configured": bool(self.key),
            "reachable": False,
            "version": None,
            "model_alias": None,
            "model": None,
            "provider": None,
            "error": None,
        }
        try:
            with httpx.Client(timeout=5, trust_env=False) as client:
                health = client.get(f"{self.base_url}/health")
                if health.status_code == 200:
                    result["reachable"] = True
                    result["version"] = health.json().get("version")
                if not self.key:
                    return result
                headers = self._headers()
                capabilities = client.get(
                    f"{self.base_url}/v1/capabilities", headers=headers
                )
                if capabilities.status_code == 200:
                    result["model_alias"] = capabilities.json().get("model")
                options = client.get(
                    f"{self.base_url}/api/model/options", headers=headers
                )
                if options.status_code == 200:
                    payload = options.json()
                    result["model"] = payload.get("model")
                    result["provider"] = payload.get("provider")
        except Exception as exc:  # noqa: BLE001 - surface a short, sanitized reason
            result["error"] = type(exc).__name__
        return result

    # --- streaming chat ---------------------------------------------------

    async def stream_chat(self, messages: list[dict], session_id: str):
        """Yield normalized events: delta, tool, usage.

        Uses Chat Completions with an explicit Hermes session id so the
        conversation mapping is stable across gateway restarts.
        """
        if not self.key:
            raise HermesError(
                "Hermes API server key is not configured (set HERMES_API_SERVER_KEY)."
            )
        payload = {
            "model": settings.HERMES_CHAT_MODEL,
            "messages": messages,
            "stream": True,
        }
        headers = {**self._headers(), "X-Hermes-Session-Id": session_id}
        timeout = httpx.Timeout(self.timeout, connect=10)

        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/v1/chat/completions",
                json=payload,
                headers=headers,
            ) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", "replace")
                    raise HermesError(
                        f"Hermes returned HTTP {response.status_code}: {body[:400]}"
                    )

                event_name = "message"
                async for line in response.aiter_lines():
                    line = line.strip()
                    if not line or line.startswith(":"):
                        continue
                    if line.startswith("event: "):
                        event_name = line[7:].strip()
                        continue
                    if not line.startswith("data: "):
                        continue
                    data = line[6:].strip()
                    if data == "[DONE]":
                        return
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue

                    if event_name.startswith("hermes.tool"):
                        yield {
                            "event": "tool",
                            "tool": chunk.get("tool"),
                            "status": chunk.get("status"),
                            "preview": chunk.get("preview"),
                        }
                        event_name = "message"
                        continue

                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        text = delta.get("content")
                        if text:
                            yield {"event": "delta", "text": text}
                    usage = chunk.get("usage")
                    if usage:
                        yield {"event": "usage", "usage": usage}
