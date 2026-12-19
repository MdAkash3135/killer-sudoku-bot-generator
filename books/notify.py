"""Push book progress to every open browser tab through Django Channels.

The Celery worker calls notify_book() after each puzzle; Channels relays it
over Redis to BookConsumer, which forwards it to the WebSocket clients.
"""

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

log = logging.getLogger(__name__)

GROUP = "books"  # every connected panel page listens to this group


def notify_book(book, puzzle=None) -> None:
    message = {"type": "book.update", "book": book.to_payload()}
    if puzzle is not None:
        message["puzzle"] = puzzle.to_summary()
    _send(message, book.pk)


def notify_book_deleted(book_id: int) -> None:
    _send({"type": "book.deleted", "id": book_id}, book_id)


def _send(message: dict, book_id: int) -> None:
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(GROUP, message)
    except Exception:  # a notification problem must never break book generation
        log.warning("could not send %s for book %s", message["type"], book_id, exc_info=True)
