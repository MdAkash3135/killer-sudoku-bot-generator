# Killer Sudoku Book Generator

Pick a level (Easy / Medium / Hard) and a quantity, click **Generate book**, watch the
progress live, then download a print-ready 6×9 inch PDF: one puzzle per page, all
solutions at the back. Every puzzle is **proven** to have exactly one solution.

```
docker compose up
```

Then open <http://localhost:8000>. (Port taken? `WEB_PORT=8080 docker compose up`.)

---

## Contents

1. [Architecture](#architecture)
2. [The engine: `killer_engine/`](#the-engine-killer_engine)
3. [How difficulty is measured](#how-difficulty-is-measured)
4. [How uniqueness is proven](#how-uniqueness-is-proven)
5. [The Django panel, Celery and Channels](#the-django-panel-celery-and-channels)
6. [The PDF book](#the-pdf-book)
7. [Running with Docker](#running-with-docker)
8. [Running locally (your own PostgreSQL + Redis)](#running-locally-your-own-postgresql--redis)
9. [Tests](#tests)
10. [Project layout](#project-layout)

---

## Architecture

```
 Browser ──POST /──▶ Django view ──creates──▶ Book row (PostgreSQL)
    ▲                     │
    │                     └─ on commit ─▶ Redis (db 0) ─▶ Celery worker(s)
    │                                                       │
    │                                     generate_book ─▶ one generate_puzzle task per puzzle
    │                                                       │   (run in parallel, one per CPU core)
    │                                                       │   killer_engine.generate(level, seed)
    │                                                       │   killer_engine.verify(puzzle)
    │                                                       │   save Puzzle, progress +1
    │                                                       │
    │                                     last puzzle ─▶ build_book_pdf ─▶ books/pdf.py (ReportLab)
    │                                                       │
    └──── WebSocket ws/books/ ◀── Django Channels ◀── Redis (db 1) ◀── notify_book() after every step
```

| Service (compose) | What it runs |
|---|---|
| `db` | PostgreSQL 17 |
| `redis` | Redis 7 — Celery broker (db 0) and Channels layer (db 1) |
| `migrate` | `manage.py migrate`, runs once before the others start |
| `web` | Daphne (ASGI): Django pages + Channels WebSockets |
| `worker` | Celery worker, one process per CPU core |

**The rule of the codebase:** all puzzle logic lives in `killer_engine/`, a plain Python
package with no Django imports. Django and the PDF code only call
`generate()` / `verify()` and draw the dict they return. A test enforces this
(`tests/test_architecture.py`).

---

## The engine: `killer_engine/`

```python
from killer_engine import generate, verify

puzzle = generate("hard", seed=42)   # JSON-ready dict
verify(puzzle)                       # True  -> exactly one solution
```

`generate(level, seed)` returns:

```json
{
  "level": "hard",
  "seed": 42,
  "grid": [[0, 0, ...], ...],                       // 9x9, 0 = empty (no given digits)
  "cages": [{"cells": [[0, 0], [0, 1]], "sum": 11}, ...],
  "solution": [[5, 6, ...], ...],                   // 9x9
  "difficulty": {
    "level": "hard", "score": 433, "max_tier": 3,
    "techniques": {"naked_single": 51, "cage_combination": 28, "innies_outies": 16, "cage_permutation": 11, ...}
  }
}
```

**Same seed → same puzzle.** All randomness comes from one
`random.Random("killer-sudoku:{level}:{seed}")`; nothing uses the global random
module or the clock.

How a puzzle is made (`generator.py`):

1. **Solution** — fill a random valid sudoku (`grid.py`).
2. **Cages** — grow connected cages over it with no repeated digit; the sum is
   read from the solution (`cages.py`). Cage sizes are weighted per level, but that
   only *steers* the generator — it does not decide the level.
3. **Make it unique** — ask the exact solver for up to 2 solutions. If it finds a
   second one, split a cage where the two solutions differ, and repeat. Splitting
   a cage only adds information, so this always converges.
4. **Fit the level** — run the human-style logic solver limited to the level's
   techniques. If it gets stuck, split a big cage where it got stuck (more info =
   easier). If the hardest technique actually needed is *below* the level, the
   puzzle is too easy: throw it away and try again.

---

## How difficulty is measured

Difficulty is decided by **how the puzzle can be solved**, not by cage count or
randomness. `logic.py` contains a second solver that never guesses: it only uses
named human techniques and always tries the simplest one first. After every
successful step it starts again from the simplest technique, so a harder technique
is only used when nothing easier works.

| Tier | Level | Techniques (weight per use) |
|---|---|---|
| 1 | **Easy** | naked single (1), hidden single (1), cage combinations (2), rule of 45 leaving one cell (3) |
| 2 | **Medium** | + innies/outies — rule of 45 leaving several cells (6), naked pair (6) |
| 3 | **Hard** | + cage permutations (12), pointing/claiming (12), hidden pair (15), naked triple (15), rule of 45 across several rows/columns (20) |
| 4 | rejected | the logic solver gets stuck → it would need guessing |

* **Level** = the hardest tier the solver *needed*. A Hard puzzle cannot be solved
  with Medium techniques only; an Easy one never needs anything beyond tier 1.
* **Score** = Σ (weight × times used). It ranks puzzles *within* a level (shown on
  each puzzle page and in the panel): a Hard puzzle that needs ten permutation steps
  scores higher than one needing a single pointing step.
* The logic solver's final grid is asserted to equal the solution, so the grading
  never "solves" a different puzzle.

---

## How uniqueness is proven

`solver.py` is an exact, complete solver: constraint propagation (cage
combinations, rule-of-45 virtual cages, singles) plus backtracking on the cell
with the fewest candidates. `count_solutions(..., limit=2)` explores the whole
search space and stops at 2:

* found **1** → no second solution exists → **unique** (this is the proof)
* found **2** → not unique
* found **0** → impossible

`verify(puzzle)` re-checks a puzzle **from scratch**: valid structure (all 81 cells
in exactly one cage, cages connected, sums are integers), then `count_solutions`
must return exactly 1, and if a solution is stored it must equal the one found.

In the app, every puzzle is verified **again** by the Celery task before it is
saved; a puzzle that fails `verify()` fails the book instead of reaching the PDF.

---

## The Django panel, Celery and Channels

**Panel** (`/`): choose level, quantity (1–300, configurable with
`BOOK_MAX_QUANTITY`), and optionally a title and a seed. *Generate book* creates a
`Book` row and queues the Celery task **after the transaction commits**. The book
page shows a live progress bar, each puzzle as it is generated (seed, cage count,
difficulty score, ✓ verified, raw JSON), and the download button when ready.

**Background work** (`books/tasks.py`):

* `generate_book` fans out one `generate_puzzle` task per puzzle, so all worker
  processes work on the same book at once (Hard puzzles take several seconds each).
* Puzzle *n* uses seed `base_seed + n − 1`. If the engine can't use that seed, or it
  would duplicate a puzzle already in the book (checked by a fingerprint with a
  DB unique constraint), the slot moves on by `quantity` — so slots never compete
  for a seed and the same level + seed + quantity always gives the same book,
  whatever order the workers finish in.
* Progress is updated under a row lock; the task that saves the **last** puzzle
  queues `build_book_pdf`.
* Tasks are idempotent and use `acks_late`: if a worker dies, the task is
  re-delivered and continues — puzzles already saved are kept. A failed book can be
  retried from its page.

**Live updates** (`books/notify.py`, `books/consumers.py`): after each step the
worker calls `notify_book()`, which `group_send`s over the Redis channel layer to
every connected `ws/books/` WebSocket. The browser updates progress bars, adds puzzle
rows, and shows a **"Book ready — Download PDF"** toast on any open page. On connect
the socket sends a snapshot, so a page never shows stale state. If the WebSocket is
down, the page falls back to polling `/books/<id>/status/` and reconnects with backoff.

Other endpoints: `/books/<id>/pdf/` (`?download=1` to download),
`/books/<id>/puzzles/<n>.json` (the raw `generate()` output), `/admin/`.

---

## The PDF book

`books/pdf.py` (ReportLab) only draws the dicts; it contains no puzzle logic.

* **Trim size** 6 × 9 in (432 × 648 pt), no bleed.
* **Mirrored margins** for binding: 0.75 in inside (gutter), 0.5 in outside,
  0.6 in top/bottom — the gutter swaps sides between right- and left-hand pages.
* **Page numbers** on every page except the title page, inside the bottom margin.
* **Fonts embedded** (DejaVu Sans) — print-on-demand services reject non-embedded fonts.
* **Pages:** title → how to play → one puzzle per page (puzzle 1 on a right-hand
  page) → solutions at the back, 6 per page. Each puzzle page says which page its
  solution is on.
* **Cages** are drawn as dashed outlines inset inside the cells (including correct
  inner corners), with the sum in the top-left cell of each cage on a white patch so
  it never collides with the dashes. 0.5 in cells leave room for pencil marks.

---

## Running with Docker

```bash
docker compose up
```

That builds the image, starts PostgreSQL and Redis, runs migrations, then starts
the web server and the worker. Open <http://localhost:8000>.

Optional environment variables (put them in front of the command or in a `.env` file):

| Variable | Default | |
|---|---|---|
| `WEB_PORT` | `8000` | host port |
| `WORKER_CONCURRENCY` | CPU cores | Celery worker processes |
| `DJANGO_DEBUG` | `0` | |
| `DJANGO_SECRET_KEY` | dev value | **set this in production** |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1],web` | |

Run the tests inside Docker:

```bash
docker compose run --rm web pytest
```

Create an admin user: `docker compose run --rm web python manage.py createsuperuser`.

---

## Running locally (your own PostgreSQL + Redis)

### 1. Create the database (once)

```bash
sudo -u postgres psql -c "CREATE USER killer WITH PASSWORD 'killer' CREATEDB;"
sudo -u postgres psql -c "CREATE DATABASE killer_sudoku OWNER killer;"
```

`CREATEDB` lets the test runner create and drop its own throw-away test database.

### 2. Install and run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # adjust if your DB user/password differ
python manage.py migrate
```

Then, in two terminals:

```bash
python manage.py runserver      # Daphne: HTTP + WebSockets on :8000
celery -A config worker -l info # the background worker
```

Redis must be running on `localhost:6379` (`REDIS_URL` in `.env`).

---

## Tests

```bash
pytest                              # everything (needs PostgreSQL)
pytest tests/test_engine.py         # engine only, no database needed
KILLER_TEST_SEEDS=50 pytest tests/test_engine.py   # more puzzles per level
```

| File | Checks |
|---|---|
| `test_engine.py` | For many seeds × 3 levels: `verify()` is True (exactly one solution), cages cover all 81 cells once, are connected, have no repeated digit and the right sum; the solution is a valid sudoku; the graded level matches; same seed → same puzzle; `verify()` rejects multi-solution, impossible, malformed and wrong-solution puzzles. The structural checks are written independently of the engine. |
| `test_book_task.py` | A full book per level through the Celery task: every puzzle passes `verify()` and the independent cage checks, no duplicates, seeds rebuild the same puzzles, same seed → same book; PDF is 6×9 in, has the right page count, one puzzle per page and page numbers; progress is pushed after every puzzle; crash/redelivery resumes; skipped seeds, duplicates and a failing `verify()` are handled. |
| `test_views.py` | Form validation, task queued after commit, status JSON, PDF download, puzzle JSON, retry and delete. |
| `test_consumers.py` | WebSocket: snapshot on connect, live updates relayed from the worker, foreign origins refused. |
| `test_architecture.py` | `killer_engine` has no Django imports; Django code imports only `generate`, `verify`, `LEVELS`. |

---

## Project layout

```
killer_engine/          pure Python, no Django
  __init__.py           public API: generate, verify, LEVELS
  generator.py          generate() / verify() pipeline
  grid.py               random full sudoku
  cages.py              cage growing and splitting
  solver.py             exact solver: counts solutions (uniqueness proof)
  logic.py              human-style solver: difficulty grading
  rule45.py             rule-of-45 virtual cages
  common.py             cells, houses, sum combinations
config/                 Django project: settings, urls, asgi (Channels), celery
books/                  Django app
  models.py             Book, Puzzle
  views.py forms.py     the panel
  tasks.py              Celery tasks
  notify.py             push progress to the channel layer
  consumers.py routing.py   WebSocket endpoint
  pdf.py                6x9 PDF book (ReportLab)
  templates/ static/    UI
tests/                  pytest
Dockerfile  docker-compose.yml  docker/entrypoint.sh
```
