"""Panel views. They create Book rows, queue the Celery task and serve results.
No puzzle logic here: that lives in killer_engine, called from books/tasks.py."""

from django.contrib import messages
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView
from django.views.generic.detail import BaseDetailView, SingleObjectMixin

from .forms import BookForm
from .models import Book, Puzzle
from .notify import notify_book_deleted
from .tasks import generate_book

RECENT_BOOKS = 50


class BookCreateView(CreateView):
    """Home page: the "new book" form plus the list of recent books."""

    model = Book
    form_class = BookForm
    template_name = "books/index.html"
    # success_url: CreateView redirects to book.get_absolute_url()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["books"] = Book.objects.all()[:RECENT_BOOKS]
        return context

    def form_valid(self, form):
        response = super().form_valid(form)  # saves the book -> self.object
        book = self.object
        # queue only after the row is committed, so the worker can see it
        transaction.on_commit(lambda: generate_book.delay(book.pk))
        messages.success(self.request, f"“{book.display_title}” queued.")
        return response


class BookDetailView(DetailView):
    model = Book
    template_name = "books/detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["puzzles"] = self.object.puzzles.all()
        return context


class BookStatusView(BaseDetailView):
    """JSON progress — used by the page when the WebSocket is unavailable,
    and (?puzzles=1) to fill in puzzle rows the page missed while connecting."""

    model = Book
    http_method_names = ["get", "head", "options"]

    def render_to_response(self, context):
        payload = self.object.to_payload()
        if self.request.GET.get("puzzles"):
            payload["puzzles"] = [p.to_summary() for p in self.object.puzzles.all()]
        return JsonResponse(payload)


class BookPdfView(BaseDetailView):
    model = Book
    http_method_names = ["get", "head", "options"]

    def render_to_response(self, context):
        book = self.object
        if not book.pdf:
            raise Http404("PDF not ready yet")
        return FileResponse(
            book.pdf.open("rb"),
            content_type="application/pdf",
            as_attachment="download" in self.request.GET,
            filename=f"killer-sudoku-{book.level}-{book.pk}.pdf",
        )


class PuzzleJsonView(BaseDetailView):
    """The raw generate() output for one puzzle (what a larger system would consume)."""

    http_method_names = ["get", "head", "options"]

    def get_object(self, queryset=None):
        return get_object_or_404(Puzzle, book_id=self.kwargs["pk"], number=self.kwargs["number"])

    def render_to_response(self, context):
        return JsonResponse(self.object.data, json_dumps_params={"indent": 2})


class BookRetryView(SingleObjectMixin, View):
    model = Book
    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        book = self.object = self.get_object()
        if book.status == Book.Status.FAILED:
            book.status = Book.Status.QUEUED
            book.error = ""
            book.save(update_fields=["status", "error"])
            transaction.on_commit(lambda: generate_book.delay(book.pk))
            messages.info(request, "Retrying — already generated puzzles are kept.")
        return redirect(book)


class BookDeleteView(DeleteView):
    """Delete any book, finished or not. A book that is still being built is
    stopped: its remaining Celery tasks find the row gone and exit (tasks.py)."""

    model = Book
    success_url = reverse_lazy("books:index")
    http_method_names = ["post"]  # the confirm step is a JS confirm() in the page

    def form_valid(self, form):
        book = self.object
        book_id, title, was_running = book.pk, book.display_title, not book.is_finished
        if book.pdf:
            book.pdf.delete(save=False)
        response = super().form_valid(form)  # deletes the row (and its puzzles), redirects to success_url
        # tell every open tab, once the delete is committed
        transaction.on_commit(lambda: notify_book_deleted(book_id))
        messages.info(self.request, f"{'Stopped and deleted' if was_running else 'Deleted'} “{title}”.")
        return response
