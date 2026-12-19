from django.urls import path

from . import views

app_name = "books"

urlpatterns = [
    path("", views.BookCreateView.as_view(), name="index"),
    path("books/<int:pk>/", views.BookDetailView.as_view(), name="detail"),
    path("books/<int:pk>/status/", views.BookStatusView.as_view(), name="status"),
    path("books/<int:pk>/pdf/", views.BookPdfView.as_view(), name="pdf"),
    path("books/<int:pk>/puzzles/<int:number>.json", views.PuzzleJsonView.as_view(), name="puzzle_json"),
    path("books/<int:pk>/retry/", views.BookRetryView.as_view(), name="retry"),
    path("books/<int:pk>/delete/", views.BookDeleteView.as_view(), name="delete"),
]
