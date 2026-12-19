"""Django Channels: the WebSocket sends a snapshot on connect and relays task updates."""

import pytest
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator

from books.models import Book
from books.notify import notify_book, notify_book_deleted
from config.asgi import application

pytestmark = [pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]


async def test_snapshot_then_live_updates():
    book = await database_sync_to_async(Book.objects.create)(level="easy", quantity=10, base_seed=1)

    ws = WebsocketCommunicator(application, "/ws/books/", headers=[(b"origin", b"http://localhost"), (b"host", b"localhost")])
    connected, _ = await ws.connect()
    assert connected

    snapshot = await ws.receive_json_from()
    assert snapshot["type"] == "snapshot"
    assert [b["id"] for b in snapshot["books"]] == [book.pk]

    book.progress = 4
    book.status = Book.Status.GENERATING
    await database_sync_to_async(notify_book)(book)  # what the Celery worker does

    update = await ws.receive_json_from()
    assert update["type"] == "update"
    assert update["book"]["progress"] == 4 and update["book"]["percent"] == 36

    await database_sync_to_async(notify_book_deleted)(book.pk)  # what the delete view does
    assert (await ws.receive_json_from()) == {"type": "deleted", "id": book.pk}

    await ws.send_json_to({"type": "ping"})
    assert (await ws.receive_json_from()) == {"type": "pong"}
    await ws.disconnect()


async def test_foreign_origin_is_refused():
    ws = WebsocketCommunicator(application, "/ws/books/", headers=[(b"origin", b"http://evil.example")])
    connected, _ = await ws.connect()
    assert not connected
