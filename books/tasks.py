"""Celery tasks: build a whole book in the background, in parallel.

    generate_book(book)            sets status "generating", fans out one task per puzzle
      ├─ generate_puzzle(book, 1)  generate() -> verify() -> save -> progress +1 -> notify
      ├─ generate_puzzle(book, 2)  ... these run at the same time on all worker processes
      └─ generate_puzzle(book, N)  the one that saves the LAST puzzle queues build_book_pdf
    build_book_pdf(book)           renders the PDF -> status "done" -> notify

All puzzle work is delegated to killer_engine.generate() / verify().

Determinism: puzzle slot n (1-based) uses seed  base_seed + (n - 1).
If the engine cannot use that seed, or it would duplicate a puzzle already in
the book, the slot moves on by `quantity` (base_seed + (n - 1) + j * quantity),
so slots never compete for the same seed and the result does not depend on
which worker finished first.

Every task is idempotent, so a task re-delivered after a worker crash
(acks_late) simply carries on: saved puzzles are kept.

A book can be deleted while it is being built. Every task looks the book up
again and quietly stops when the row is gone; nothing is left behind.
"""

import hashlib
import json
import logging

from celery import group, shared_task
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.utils import timezone

from killer_engine import generate, verify

from .models import Book, Puzzle
from .notify import notify_book
from .pdf import render_book

log = logging.getLogger(__name__)

MAX_SEEDS_PER_SLOT = 50  # skips are rare; this only stops an endless loop


def fingerprint(puzzle: dict) -> str:
    """Same cages + same solution -> same puzzle, whatever seed made it."""
    key = json.dumps([puzzle["cages"], puzzle["solution"]], sort_keys=True)
    return hashlib.sha1(key.encode()).hexdigest()


def seed_for(book: Book, number: int, attempt: int) -> int:
    return book.base_seed + (number - 1) + attempt * book.quantity


def _book(book_id: int, lock: bool = False) -> Book | None:
    """The book, or None if it was deleted meanwhile. lock=True needs a transaction."""
    books = Book.objects.select_for_update() if lock else Book.objects
    return books.filter(pk=book_id).first()


# ------------------------------------------------------------------- the book
@shared_task(name="books.generate_book")
def generate_book(book_id: int) -> None:
    with transaction.atomic():
        book = _book(book_id, lock=True)
        if book is None:
            return  # deleted before the worker got to it
        if book.status in (Book.Status.DONE, Book.Status.RENDERING):
            return  # duplicate delivery
        book.status = Book.Status.GENERATING
        book.error = ""
        book.started_at = book.started_at or timezone.now()
        book.progress = book.puzzles.count()
        book.save(update_fields=["status", "error", "started_at", "progress"])
        done = set(book.puzzles.values_list("number", flat=True))
    notify_book(book)

    missing = [n for n in range(1, book.quantity + 1) if n not in done]
    if missing:
        group(generate_puzzle.s(book_id, n) for n in missing).apply_async()
    else:  # resumed after every puzzle was already saved
        _start_rendering(book_id)


# ---------------------------------------------------------------- one puzzle
@shared_task(name="books.generate_puzzle")
def generate_puzzle(book_id: int, number: int) -> None:
    book = _book(book_id)
    if book is None or book.status != Book.Status.GENERATING:
        return  # book deleted, failed or already finished meanwhile
    try:
        puzzle = None
        if not book.puzzles.filter(number=number).exists():
            puzzle = _make_puzzle(book, number)
        _record_progress(book_id, puzzle)
    except Exception as exc:
        if _book(book_id) is None:
            return  # deleted while this puzzle was being made
        _fail(book_id, exc)
        raise


def _make_puzzle(book: Book, number: int) -> Puzzle:
    for attempt in range(MAX_SEEDS_PER_SLOT):
        seed = seed_for(book, number, attempt)
        try:
            data = generate(book.level, seed)
        except RuntimeError:  # the engine could not reach this level from this seed
            continue
        # The engine already guarantees uniqueness; prove it again, independently
        # of how the puzzle was built, before it can go into a book.
        if not verify(data):
            raise RuntimeError(f"verify() rejected the puzzle from seed {seed}")
        try:
            with transaction.atomic():
                # Lock the book: a concurrent delete either waits for this insert
                # (and then removes the puzzle with the book) or has already won.
                if _book(book.pk, lock=True) is None:
                    return None  # the book was deleted while generate() ran
                return Puzzle.objects.create(
                    book=book,
                    number=number,
                    seed=seed,
                    fingerprint=fingerprint(data),
                    data=data,
                    score=data["difficulty"]["score"],
                    verified=True,
                )
        except IntegrityError:
            if book.puzzles.filter(number=number).exists():
                return None  # a re-delivered copy of this task got there first
            continue  # same puzzle already in the book: next seed
    raise RuntimeError(f"no usable seed for puzzle {number}")


def _record_progress(book_id: int, puzzle: Puzzle | None) -> None:
    # Row lock: puzzle tasks finish in parallel, exactly one of them is "last".
    with transaction.atomic():
        book = _book(book_id, lock=True)
        if book is None:
            return
        book.progress = book.puzzles.count()
        is_last = book.progress >= book.quantity and book.status == Book.Status.GENERATING
        if is_last:
            book.status = Book.Status.RENDERING
        book.save(update_fields=["progress", "status"])
    notify_book(book, puzzle)
    if is_last:
        build_book_pdf.delay(book_id)


def _start_rendering(book_id: int) -> None:
    if not Book.objects.filter(pk=book_id).update(status=Book.Status.RENDERING):
        return  # deleted
    notify_book(Book.objects.get(pk=book_id))
    build_book_pdf.delay(book_id)


def _fail(book_id: int, exc: Exception) -> None:
    log.exception("book %s failed", book_id)
    with transaction.atomic():
        book = _book(book_id, lock=True)
        if book is None or book.status == Book.Status.FAILED:
            return
        book.status = Book.Status.FAILED
        book.error = f"{type(exc).__name__}: {exc}"
        book.finished_at = timezone.now()
        book.save(update_fields=["status", "error", "finished_at"])
    notify_book(book)


# ----------------------------------------------------------------------- PDF
@shared_task(name="books.build_book_pdf")
def build_book_pdf(book_id: int) -> None:
    book = _book(book_id)
    if book is None or book.status != Book.Status.RENDERING:
        return
    try:
        puzzles = [p.data for p in book.puzzles.order_by("number")]
        pdf_bytes = render_book(puzzles, title=book.display_title, level=book.get_level_display())
        if book.pdf:
            book.pdf.delete(save=False)
        book.pdf.save(f"killer-sudoku-{book.level}-{book.pk}.pdf", ContentFile(pdf_bytes), save=False)
        # filtered update: affects nothing if the book was deleted during rendering
        finished = timezone.now()
        saved = Book.objects.filter(pk=book_id, status=Book.Status.RENDERING).update(
            pdf=book.pdf.name, status=Book.Status.DONE, finished_at=finished
        )
        if not saved:
            book.pdf.delete(save=False)  # don't leave an orphan file behind
            return
        book.status, book.finished_at = Book.Status.DONE, finished
    except Exception as exc:
        if _book(book_id) is None:
            return
        _fail(book_id, exc)
        raise
    notify_book(book)
