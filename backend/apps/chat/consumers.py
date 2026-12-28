import asyncio

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.http import Http404
from rest_framework.exceptions import PermissionDenied, ValidationError

from .models import Conversation
from .services import (
    ChatBusy,
    _safe_error,
    start_turn_sync,
    stream_turn,
)


# Turns run independently of a single WebSocket connection so navigating away
# or reconnecting does not abort the assistant mid-tool-call. The task is
# keyed by conversation id in this single-process ASGI server so a reconnect
# can still stop the active turn.
_active_tasks: dict[str, asyncio.Task] = {}


def _active_task(conversation_id: str) -> asyncio.Task | None:
    task = _active_tasks.get(conversation_id)
    if task is not None and task.done():
        _active_tasks.pop(conversation_id, None)
        return None
    return task


class ChatConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.user = self.scope["user"]
        if not self.user.is_authenticated:
            await self.close(code=4401)
            return

        self.conversation_id = str(
            self.scope["url_route"]["kwargs"]["conversation_id"]
        )
        if not await self._owns_conversation():
            await self.close(code=4403)
            return

        self.group_name = f"chat_{self.conversation_id}"
        self.task: asyncio.Task | None = None
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await self.send_json(
            {"type": "ready", "conversation_id": self.conversation_id}
        )

    async def disconnect(self, code):
        # Keep the active turn running after the browser socket closes; its
        # result is persisted and broadcast to any reconnected socket.
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(
                self.group_name, self.channel_name
            )

    @database_sync_to_async
    def _owns_conversation(self) -> bool:
        return Conversation.objects.filter(
            pk=self.conversation_id, workspace__owner_id=self.user.pk
        ).exists()

    async def receive_json(self, content, **kwargs):
        kind = content.get("type")
        if kind == "message.send":
            if self._busy():
                await self._error("chat_busy", "A response is already being generated.")
                return
            text = str(content.get("content", ""))
            self._start_task(text, False)
        elif kind == "message.regenerate":
            if self._busy():
                await self._error("chat_busy", "A response is already being generated.")
                return
            self._start_task(None, True)
        elif kind == "message.stop":
            task = _active_task(self.conversation_id)
            if task is not None and not task.done():
                task.cancel()
                await self.send_json({"type": "message.stopping"})
        elif kind == "ping":
            await self.send_json({"type": "pong"})
        else:
            await self._error("unknown_type", "Unsupported message type.")

    def _busy(self) -> bool:
        return _active_task(self.conversation_id) is not None

    def _start_task(self, content: str | None, regenerate: bool) -> None:
        task = asyncio.create_task(self._run(content, regenerate))
        self.task = task
        _active_tasks[self.conversation_id] = task

        def _cleanup(done: asyncio.Task) -> None:
            if _active_tasks.get(self.conversation_id) is done:
                _active_tasks.pop(self.conversation_id, None)

        task.add_done_callback(_cleanup)

    async def _run(self, content, regenerate: bool):
        try:
            ctx = await database_sync_to_async(start_turn_sync)(
                self.conversation_id, self.user.pk, content, regenerate
            )
        except ChatBusy as exc:
            await self._error("chat_busy", str(exc))
            return
        except (PermissionDenied, ValidationError, Http404) as exc:
            await self._error("rejected", _safe_error(exc))
            return
        except Exception as exc:  # noqa: BLE001
            await self._error("chat_error", _safe_error(exc))
            return

        await self._broadcast(
            {
                "type": "message.started",
                "conversation_id": ctx["conversation_id"],
                "user_message": ctx["user_message"],
                "assistant_message_id": ctx["assistant_message_id"],
                "title": ctx["title"],
                "regenerate": ctx["regenerate"],
            }
        )

        try:
            async for event in stream_turn(ctx):
                if event["type"] == "delta":
                    await self._broadcast(
                        {
                            "type": "message.delta",
                            "message_id": ctx["assistant_message_id"],
                            "delta": event["delta"],
                        }
                    )
                elif event["type"] == "tool":
                    await self._broadcast(
                        {
                            "type": "message.tool",
                            "message_id": ctx["assistant_message_id"],
                            "tool": event.get("tool"),
                            "tool_status": event.get("status"),
                            "preview": event.get("preview"),
                        }
                    )
                elif event["type"] == "completed":
                    await self._broadcast(
                        {"type": "message.completed", "message": event["message"]}
                    )
                elif event["type"] == "stopped":
                    await self._broadcast(
                        {"type": "message.stopped", "message": event["message"]}
                    )
                elif event["type"] == "error":
                    await self._broadcast(
                        {
                            "type": "message.failed",
                            "message": event["message"],
                            "error": event["error"],
                        }
                    )
        except asyncio.CancelledError:
            # stream_turn finalizes the cancelled message and yields "stopped"
            # before re-raising.
            pass
        except Exception as exc:  # noqa: BLE001
            await self._broadcast(
                {"type": "error", "code": "chat_error", "message": _safe_error(exc)}
            )

    async def _broadcast(self, payload: dict):
        await self.channel_layer.group_send(
            self.group_name, {"type": "chat.event", "payload": payload}
        )

    async def chat_event(self, event):
        await self.send_json(event["payload"])

    async def _error(self, code: str, message: str):
        await self.send_json({"type": "error", "code": code, "message": message})
