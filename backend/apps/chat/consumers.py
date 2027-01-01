from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.http import Http404
from rest_framework.exceptions import PermissionDenied, ValidationError

from .models import Conversation
from .services import ChatBusy, _safe_error, start_turn_sync
from .turns import active_task, group_name, start_task, stream_to_chat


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

        self.group_name = group_name(self.conversation_id)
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
            await self._start(str(content.get("content", "")), False)
        elif kind == "message.regenerate":
            await self._start(None, True)
        elif kind == "message.stop":
            task = active_task(self.conversation_id)
            if task is not None:
                task.cancel()
                await self.send_json({"type": "message.stopping"})
        elif kind == "ping":
            await self.send_json({"type": "pong"})
        else:
            await self._error("unknown_type", "Unsupported message type.")

    async def _start(self, content: str | None, regenerate: bool) -> None:
        if active_task(self.conversation_id) is not None:
            await self._error("chat_busy", "A response is already being generated.")
            return
        start_task(self.conversation_id, self._run(content, regenerate))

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
        await stream_to_chat(ctx)

    async def chat_event(self, event):
        await self.send_json(event["payload"])

    async def _error(self, code: str, message: str):
        await self.send_json({"type": "error", "code": code, "message": message})
