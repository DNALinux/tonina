import asyncio
import contextlib
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.workspaces.models import Workspace

from .models import EventRecord


class RunConsumer(AsyncJsonWebsocketConsumer):
    """Replay + poll the EventRecord outbox for one workspace.

    The Runtime Service is a separate process, so it cannot publish into this
    process's in-memory channel layer. The outbox is the cross-process bridge;
    each connected client replays events after its cursor and then polls.
    """

    async def connect(self):
        self.user = self.scope.get("user")
        if self.user is None or not self.user.is_authenticated:
            await self.close(code=4401)
            return
        self.workspace_id = str(self.scope["url_route"]["kwargs"]["workspace_id"])
        if not await self._owns_workspace():
            await self.close(code=4403)
            return

        query = parse_qs(self.scope.get("query_string", b"").decode("utf-8", "replace"))
        try:
            self.cursor = int((query.get("last_seen_seq") or ["0"])[0])
        except (TypeError, ValueError):
            self.cursor = 0
        self.poll_task: asyncio.Task | None = None

        await self.accept()
        await self.send_json(
            {"type": "ready", "workspace_id": self.workspace_id, "cursor": self.cursor}
        )
        self.poll_task = asyncio.create_task(self._poll())

    async def disconnect(self, code):
        if self.poll_task is not None:
            self.poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self.poll_task

    async def receive_json(self, content, **kwargs):
        if content.get("type") == "subscribe":
            try:
                self.cursor = max(0, int(content.get("last_seen_seq", self.cursor)))
            except (TypeError, ValueError):
                pass
            await self.send_json({"type": "subscribed", "cursor": self.cursor})
        elif content.get("type") == "ping":
            await self.send_json({"type": "pong"})

    async def _poll(self):
        while True:
            try:
                events = await self._fetch()
                for event in events:
                    await self.send_json(event)
                    self.cursor = event["seq"]
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep the socket honest
                await self.send_json(
                    {
                        "type": "error",
                        "code": "poll_failed",
                        "message": f"{type(exc).__name__}: {str(exc)[:300]}",
                    }
                )
                await asyncio.sleep(1)
                continue
            await asyncio.sleep(0.25)

    @database_sync_to_async
    def _fetch(self) -> list[dict]:
        rows = (
            EventRecord.objects.filter(
                workspace_id=self.workspace_id, seq__gt=self.cursor
            )
            .order_by("seq")[:200]
        )
        return [
            {"seq": row.seq, "type": row.type, "payload": row.payload}
            for row in rows
        ]

    @database_sync_to_async
    def _owns_workspace(self) -> bool:
        return Workspace.objects.filter(
            pk=self.workspace_id, owner_id=self.user.pk
        ).exists()
