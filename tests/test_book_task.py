"""The Celery task end to end: every puzzle in a generated book is unique,
has valid cages, matches its level, and can be rebuilt from its seed."""

import io
import math
from unittest import mock

import pytest
from conftest import assert_valid_puzzle
from pypdf import PdfReader

from books.models import Book
from books.pdf import SOLUTIONS_PER_PAGE
from books.tasks import fingerprint, generate_book, generate_puzzle
from killer_engine import generate, verify

pytestmark = pytest.mark.django_db


def make_book(level="easy", quantity=4, seed=1000):
    return Book.objects.create(level=level, quantity=quantity, base_seed=seed)


@pytest.mark.parametrize("level", ["easy", "medium", "hard"])
def test_book_puzzles_are_unique_and_valid(level):
    book = make_book(level, quantity=4)
    generate_book(book.pk)
    book.refresh_from_db()

    assert book.status == Book.Status.DONE, book.error
    assert book.progress == 4 and book.percent == 100
    puzzles = list(book.puzzles.all())
    assert [p.number for p in puzzles] == [1, 2, 3, 4]
    assert len({fingerprint(p.data) for p in puzzles}) == 4, "no duplicate puzzles in a book"
    for p in puzzles:
        assert p.verified
        assert verify(p.data), "exactly one solution"           # re-proved from scratch here
        assert_valid_puzzle(p.data)
        assert p.data["difficulty"]["level"] == level
        assert p.score == p.data["difficulty"]["score"]
        assert generate(level, p.seed) == p.data, "seed must rebuild the same puzzle"


def test_same_seed_gives_same_book():
    a, b = make_book("medium", 3, seed=77), make_book("medium", 3, seed=77)
    generate_book(a.pk)
    generate_book(b.pk)
    assert [p.data for p in a.puzzles.all()] == [p.data for p in b.puzzles.all()]


def test_book_pdf_layout():
    n = 7
    book = make_book("easy", quantity=n)
    generate_book(book.pk)
    book.refresh_from_db()

    reader = PdfReader(io.BytesIO(book.pdf.read()))
    expected_pages = 2 + n + math.ceil(n / SOLUTIONS_PER_PAGE)  # title + how-to + puzzles + solutions
    assert len(reader.pages) == expected_pages
    for page in reader.pages:  # 6 x 9 inch trim
        assert (float(page.mediabox.width), float(page.mediabox.height)) == (432.0, 648.0)

    texts = [page.extract_text() for page in reader.pages]
    for number in range(1, n + 1):  # one puzzle per page, in order
        assert f"Puzzle {number}" in texts[1 + number]
    assert "Solutions" in texts[2 + n]
    for page_no, text in enumerate(texts[1:], start=2):  # every page after the title is numbered
        assert text.strip().splitlines()[-1].strip() == str(page_no)


def test_progress_is_pushed_after_every_puzzle():
    book = make_book("easy", quantity=3)
    sent = []  # (status, progress, puzzle number) at the moment of each push
    with mock.patch(
        "books.tasks.notify_book",
        side_effect=lambda b, p=None: sent.append((b.status, b.progress, p and p.number)),
    ):
        generate_book(book.pk)
    assert sent == [
        ("generating", 0, None),
        ("generating", 1, 1),
        ("generating", 2, 2),
        ("rendering", 3, 3),   # the task that saves the last puzzle queues the PDF
        ("done", 3, None),
    ]


def test_seeds_are_base_seed_plus_position():
    book = make_book("easy", quantity=3, seed=500)
    generate_book(book.pk)
    assert list(book.puzzles.values_list("number", "seed")) == [(1, 500), (2, 501), (3, 502)]


def test_task_resumes_after_a_crash():
    """acks_late re-delivers work whose worker died; finished puzzles are kept."""
    book = make_book("easy", quantity=3)
    Book.objects.filter(pk=book.pk).update(status=Book.Status.GENERATING)
    generate_puzzle(book.pk, 1)
    generate_puzzle(book.pk, 3)  # ... and then the worker died
    before = dict(book.puzzles.values_list("number", "seed"))

    with mock.patch("books.tasks.generate", wraps=generate) as engine:
        generate_book(book.pk)  # re-delivered
    assert engine.call_count == 1  # only puzzle 2 was missing
    book.refresh_from_db()
    assert book.status == Book.Status.DONE and book.pdf
    after = dict(book.puzzles.values_list("number", "seed"))
    assert {n: after[n] for n in before} == before and len(after) == 3


def test_redelivered_puzzle_task_is_harmless():
    book = make_book("easy", quantity=1)
    generate_book(book.pk)
    generate_puzzle(book.pk, 1)  # duplicate delivery after the book is done
    assert book.puzzles.count() == 1


def test_skips_seeds_the_engine_cannot_use():
    book = make_book("easy", quantity=2, seed=50)
    real = generate

    def flaky(level, seed):
        if seed == 50:
            raise RuntimeError("no puzzle for this seed")
        return real(level, seed)

    with mock.patch("books.tasks.generate", side_effect=flaky):
        generate_book(book.pk)
    # slot 1 moves on by `quantity` (50 -> 52) so it never takes slot 2's seed (51)
    assert list(book.puzzles.values_list("number", "seed")) == [(1, 52), (2, 51)]


def test_duplicate_puzzles_are_refused():
    book = make_book("easy", quantity=2, seed=70)
    real = generate
    with mock.patch("books.tasks.generate", side_effect=lambda lvl, seed: real(lvl, 70 if seed == 71 else seed)):
        generate_book(book.pk)
    book.refresh_from_db()
    assert book.status == Book.Status.DONE
    assert list(book.puzzles.values_list("number", "seed")) == [(1, 70), (2, 73)]


def test_a_puzzle_that_fails_verify_never_reaches_the_book():
    book = make_book("easy", quantity=2)
    with mock.patch("books.tasks.verify", return_value=False):
        generate_book(book.pk)
    book.refresh_from_db()
    assert book.status == Book.Status.FAILED
    assert "verify() rejected" in book.error
    assert book.puzzles.count() == 0
    assert not book.pdf
