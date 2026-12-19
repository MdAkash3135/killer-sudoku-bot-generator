"""Database models. They store what killer_engine returns; they contain no puzzle logic."""

from django.db import models
from django.urls import reverse


class Level(models.TextChoices):
    EASY = "easy", "Easy"
    MEDIUM = "medium", "Medium"
    HARD = "hard", "Hard"


class Book(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        GENERATING = "generating", "Generating puzzles"
        RENDERING = "rendering", "Building PDF"
        DONE = "done", "Ready"
        FAILED = "failed", "Failed"

    title = models.CharField(max_length=120, blank=True)
    level = models.CharField(max_length=10, choices=Level.choices)
    quantity = models.PositiveIntegerField()  # range checked by BookForm (BOOK_MAX_QUANTITY)
    # Puzzle n is generate(level, base_seed + n - 1), see tasks.py for the rare skips.
    # Same level + base_seed + quantity -> same book.
    base_seed = models.BigIntegerField()

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    progress = models.PositiveIntegerField(default=0, help_text="puzzles generated so far")
    error = models.TextField(blank=True)
    pdf = models.FileField(upload_to="books/", blank=True)
    task_id = models.CharField(max_length=64, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return self.display_title

    # ------------------------------------------------------------ helpers
    @property
    def display_title(self) -> str:
        return self.title or f"Killer Sudoku — {self.get_level_display()} ({self.quantity})"

    @property
    def is_finished(self) -> bool:
        return self.status in (self.Status.DONE, self.Status.FAILED)

    @property
    def percent(self) -> int:
        """0-100. Each puzzle is one step, building the PDF is the last step."""
        if self.status == self.Status.DONE:
            return 100
        return int(100 * self.progress / (self.quantity + 1))

    @property
    def duration_seconds(self) -> float | None:
        if self.started_at and self.finished_at:
            return (self.finished_at - self.started_at).total_seconds()
        return None

    def get_absolute_url(self) -> str:
        return reverse("books:detail", args=[self.pk])

    def to_payload(self) -> dict:
        """What the browser receives over the WebSocket and the JSON status endpoint."""
        return {
            "id": self.pk,
            "title": self.display_title,
            "level": self.level,
            "quantity": self.quantity,
            "progress": self.progress,
            "percent": self.percent,
            "status": self.status,
            "status_label": self.get_status_display(),
            "finished": self.is_finished,
            "error": self.error,
            "detail_url": self.get_absolute_url(),
            "pdf_url": reverse("books:pdf", args=[self.pk]) if self.pdf else None,
        }


class Puzzle(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="puzzles")
    number = models.PositiveIntegerField(help_text="1-based position in the book")
    seed = models.BigIntegerField(help_text="generate(book.level, seed) rebuilds this puzzle")
    fingerprint = models.CharField(max_length=40, help_text="hash of cages + solution, to refuse duplicates")
    data = models.JSONField(help_text="the dict returned by killer_engine.generate()")
    score = models.PositiveIntegerField(help_text="difficulty score from the logic grader")
    verified = models.BooleanField(default=False, help_text="killer_engine.verify() returned True")

    class Meta:
        ordering = ["book", "number"]
        constraints = [
            models.UniqueConstraint(fields=["book", "number"], name="unique_puzzle_number"),
            models.UniqueConstraint(fields=["book", "seed"], name="unique_puzzle_seed"),
            models.UniqueConstraint(fields=["book", "fingerprint"], name="unique_puzzle_in_book"),
        ]

    def __str__(self) -> str:
        return f"{self.book} #{self.number}"

    @property
    def techniques(self) -> dict:
        return self.data.get("difficulty", {}).get("techniques", {})

    def to_summary(self) -> dict:
        return {"number": self.number, "seed": self.seed, "score": self.score, "cages": len(self.data["cages"])}
