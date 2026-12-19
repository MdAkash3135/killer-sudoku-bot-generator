"""The Django panel: form, queuing the Celery task, status JSON, PDF download."""

import json
from pathlib import Path
from unittest import mock

import pytest
from django.urls import reverse

from books import tasks
from books.models import Book, Puzzle
from books.tasks import build_book_pdf, generate_book, generate_puzzle

pytestmark = pytest.mark.django_db


def test_index_page_renders(client):
    res = client.get(reverse("books:index"))
    assert res.status_code == 200
    assert b"Generate book" in res.content


def test_generate_book_queues_celery_task_after_commit(client, django_capture_on_commit_callbacks):
    with mock.patch("books.views.generate_book.delay") as delay:
        with django_capture_on_commit_callbacks(execute=True):
            res = client.post(reverse("books:index"), {"level": "hard", "quantity": 50})
    book = Book.objects.get()
    assert res.status_code == 302 and res["Location"] == book.get_absolute_url()
    assert (book.level, book.quantity, book.status) == ("hard", 50, Book.Status.QUEUED)
    assert book.base_seed is not None  # random seed picked when left empty
    delay.assert_called_once_with(book.pk)


@pytest.mark.parametrize(
    "data",
    [
        {"level": "easy", "quantity": 0},
        {"level": "easy", "quantity": 100000},
        {"level": "extreme", "quantity": 5},
        {"level": "easy", "quantity": 5, "base_seed": -1},
    ],
)
def test_invalid_input_is_rejected(client, data):
    with mock.patch("books.views.generate_book.delay") as delay:
        res = client.post(reverse("books:index"), data)
    assert res.status_code == 200  # form shown again with errors
    assert not Book.objects.exists()
    delay.assert_not_called()


def test_status_pdf_and_json_endpoints(client):
    book = Book.objects.create(level="easy", quantity=2, base_seed=5)
    assert client.get(reverse("books:pdf", args=[book.pk])).status_code == 404  # not ready yet

    generate_book(book.pk)

    status = client.get(reverse("books:status", args=[book.pk])).json()
    assert status["status"] == "done" and status["percent"] == 100 and status["pdf_url"]
    assert "puzzles" not in status
    status = client.get(reverse("books:status", args=[book.pk]) + "?puzzles=1").json()
    assert [p["number"] for p in status["puzzles"]] == [1, 2]

    pdf = client.get(reverse("books:pdf", args=[book.pk]) + "?download=1")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    assert "attachment" in pdf["Content-Disposition"]
    assert b"".join(pdf.streaming_content).startswith(b"%PDF")

    data = json.loads(client.get(reverse("books:puzzle_json", args=[book.pk, 1])).content)
    assert data == book.puzzles.get(number=1).data

    detail = client.get(book.get_absolute_url())
    assert detail.status_code == 200 and b"verified" in detail.content


def test_retry_and_delete(client):
    book = Book.objects.create(level="easy", quantity=1, base_seed=5, status=Book.Status.FAILED, error="x")
    with mock.patch("books.views.generate_book.delay"):
        client.post(reverse("books:retry", args=[book.pk]))
    book.refresh_from_db()
    assert book.status == Book.Status.QUEUED and book.error == ""

    generate_book(book.pk)
    pdf_path = Path(book.__class__.objects.get(pk=book.pk).pdf.path)
    assert pdf_path.exists()
    assert client.get(reverse("books:delete", args=[book.pk])).status_code == 405  # POST only
    res = client.post(reverse("books:delete", args=[book.pk]))
    assert res.status_code == 302 and res["Location"] == reverse("books:index")
    assert not Book.objects.filter(pk=book.pk).exists()
    assert not pdf_path.exists()  # the PDF file goes too


def test_every_book_in_the_list_has_a_delete_button(client):
    books = [Book.objects.create(level="easy", quantity=1, base_seed=n) for n in range(3)]
    html = client.get(reverse("books:index")).content.decode()
    for book in books:
        assert f'action="{reverse("books:delete", args=[book.pk])}"' in html


def test_running_book_can_be_deleted_and_its_tasks_stop(client, django_capture_on_commit_callbacks):
    book = Book.objects.create(level="easy", quantity=3, base_seed=5, status=Book.Status.GENERATING)
    with mock.patch("books.views.notify_book_deleted") as notify:
        with django_capture_on_commit_callbacks(execute=True):
            res = client.post(reverse("books:delete", args=[book.pk]))
    assert res.status_code == 302 and not Book.objects.filter(pk=book.pk).exists()
    notify.assert_called_once_with(book.pk)  # open tabs drop the book

    # tasks still queued in Redis for this book run later and simply stop
    generate_book(book.pk)
    generate_puzzle(book.pk, 1)
    build_book_pdf(book.pk)
    assert not Puzzle.objects.exists()


def test_book_deleted_while_a_puzzle_is_generated(client):
    book = Book.objects.create(level="easy", quantity=2, base_seed=5, status=Book.Status.GENERATING)
    real_generate = tasks.generate

    def generate_then_delete(level, seed):
        data = real_generate(level, seed)
        Book.objects.filter(pk=book.pk).delete()  # user clicks Delete meanwhile
        return data

    with mock.patch("books.tasks.generate", side_effect=generate_then_delete):
        generate_puzzle(book.pk, 1)  # no exception, no retry storm over other seeds
    assert not Puzzle.objects.exists()
