"""WebSocket endpoint ws/books/ — live progress and "book ready" notifications."""

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .models import Book
from .notify import GROUP

SNAPSHOT_SIZE = 50


class BookConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        await self.channel_layer.group_add(GROUP, self.channel_name)
        await self.accept()
        # Send the current state right away, so a page that (re)connects late
        # never shows stale progress.
        await self.send_json({"type": "snapshot", "books": await self._snapshot()})

    async def disconnect(self, code):
        await self.channel_layer.group_discard(GROUP, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if content.get("type") == "ping":
            await self.send_json({"type": "pong"})

    # called by channel_layer.group_send({"type": "book.update", ...})
    async def book_update(self, event):
        await self.send_json(
            {"type": "update", "book": event["book"], "puzzle": event.get("puzzle")}
        )

    # called by channel_layer.group_send({"type": "book.deleted", "id": ...})
    async def book_deleted(self, event):
        await self.send_json({"type": "deleted", "id": event["id"]})

    @database_sync_to_async
    def _snapshot(self):
        return [b.to_payload() for b in Book.objects.all()[:SNAPSHOT_SIZE]]
