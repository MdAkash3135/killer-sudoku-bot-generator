from django.urls import path

from .consumers import BookConsumer

websocket_urlpatterns = [
    path("ws/books/", BookConsumer.as_asgi()),
]
