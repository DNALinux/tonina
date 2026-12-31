"""Running assistant turns in the web process.

Turns run independently of a single WebSocket connection so navigating away or
reconnecting does not abort the assistant mid-tool-call. Tasks are keyed by
conversation id in this single-process ASGI server, so any connection can stop
the active turn, whether a user or a finished run started it.
"""
from __future__ import annotations

import asyncio
from collections.abc import Coroutine

from channels.layers import get_channel_layer

from .services import _safe_error, stream_turn

_active_tasks: dict[str, asyncio.Task] = {}


def group_name(conversation_id: str) -> str:
    return f"chat_{conversation_id}"


def active_task(conversation_id: str) -> asyncio.Task | None:
    task = _active_tasks.get(conversation_id)
    if task is not None and task.done():
        _active_tasks.pop(conversation_id, None)
        return None
    return task


def start_task(conversation_id: str, turn: Coroutine) -> asyncio.Task:
    task = asyncio.create_task(turn)
    _active_tasks[conversation_id] = task

    def _cleanup(done: asyncio.Task) -> None:
        if _active_tasks.get(conversation_id) is done:
            _active_tasks.pop(conversation_id, None)

    task.add_done_callback(_cleanup)
    return task


async def broadcast(conversation_id: str, payload: dict) -> None:
    await get_channel_layer().group_send(
        group_name(conversation_id), {"type": "chat.event", "payload": payload}
    )


async def stream_to_chat(ctx: dict) -> None:
    """Stream a started turn to every connection open on its conversation."""
    conversation_id = ctx["conversation_id"]
    message_id = ctx["assistant_message_id"]
    await broadcast(
        conversation_id,
        {
            "type": "message.started",
            "conversation_id": conversation_id,
            "user_message": ctx["user_message"],
            "assistant_message_id": message_id,
            "title": ctx["title"],
            "regenerate": ctx["regenerate"],
        },
    )
    try:
        async for event in stream_turn(ctx):
            await broadcast(conversation_id, _payload(event, message_id))
    except asyncio.CancelledError:
        # stream_turn finalizes the cancelled message and yields "stopped"
        # before re-raising.
        pass
    except Exception as exc:  # noqa: BLE001
        await broadcast(
            conversation_id,
            {"type": "error", "code": "chat_error", "message": _safe_error(exc)},
        )


def _payload(event: dict, message_id: str) -> dict:
    kind = event["type"]
    if kind == "delta":
        return {"type": "message.delta", "message_id": message_id, "delta": event["delta"]}
    if kind == "tool":
        return {
            "type": "message.tool",
            "message_id": message_id,
            "tool": event.get("tool"),
            "tool_status": event.get("status"),
            "preview": event.get("preview"),
        }
    if kind == "error":
        return {
            "type": "message.failed",
            "message": event["message"],
            "error": event["error"],
        }
    return {"type": f"message.{kind}", "message": event["message"]}
