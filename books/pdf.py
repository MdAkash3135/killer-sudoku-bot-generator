"""Print-ready 6 x 9 inch book, drawn with ReportLab.

Input is the list of dicts returned by killer_engine.generate(); this module
only *draws* them (cages, sums, solution digits). It contains no puzzle logic.

Book layout
-----------
    page 1          title page (no page number)
    page 2          how to play
    page 3 ...      one puzzle per page (puzzle 1 starts on a right-hand page)
    then            solutions at the back, 6 per page

Margins are mirrored for binding: the inside (gutter) margin is wider than the
outside one, and it swaps sides between right-hand (odd) and left-hand (even)
pages. Everything — page numbers included — stays inside the safe area
recommended for print-on-demand (>= 0.25 in from the trim, 0.375 in+ gutter).
"""

import io
from pathlib import Path

from reportlab.lib.colors import Color, black, white
from reportlab.lib.units import inch
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

# ------------------------------------------------------------------ geometry
PAGE_W, PAGE_H = 6 * inch, 9 * inch
MARGIN_INSIDE = 0.75 * inch    # gutter (binding side)
MARGIN_OUTSIDE = 0.5 * inch
MARGIN_TOP = 0.6 * inch
MARGIN_BOTTOM = 0.6 * inch
PAGE_NUMBER_Y = 0.35 * inch    # inside the bottom margin, well clear of the trim

PUZZLE_GRID = 4.5 * inch       # 0.5 in cells: room to write candidates
SOLUTION_GRID = 2.1 * inch
SOLUTIONS_PER_PAGE = 6         # 2 columns x 3 rows

GREY_LINE = Color(0.55, 0.55, 0.55)
SOFT = Color(0.35, 0.35, 0.35)
CAGE_LIGHT = Color(0.68, 0.68, 0.68)


# --------------------------------------------------------------------- fonts
def _register_fonts() -> tuple[str, str]:
    """Embed DejaVu Sans when available (print shops want embedded fonts)."""
    candidates = [
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/dejavu"),
        Path("/usr/share/fonts/TTF"),
    ]
    for folder in candidates:
        regular, bold = folder / "DejaVuSans.ttf", folder / "DejaVuSans-Bold.ttf"
        if regular.exists() and bold.exists():
            if "Book" not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont("Book", str(regular)))
                pdfmetrics.registerFont(TTFont("Book-Bold", str(bold)))
            return "Book", "Book-Bold"
    return "Helvetica", "Helvetica-Bold"  # fallback: standard PDF fonts


FONT, FONT_BOLD = _register_fonts()


# ---------------------------------------------------------------- page frame
class Frame:
    """The safe content box of one page, mirrored for odd/even pages."""

    def __init__(self, page_number: int):
        right_hand = page_number % 2 == 1
        self.left = MARGIN_INSIDE if right_hand else MARGIN_OUTSIDE
        self.right = PAGE_W - (MARGIN_OUTSIDE if right_hand else MARGIN_INSIDE)
        self.top = PAGE_H - MARGIN_TOP
        self.bottom = MARGIN_BOTTOM

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def center_x(self) -> float:
        return (self.left + self.right) / 2


class BookCanvas:
    def __init__(self, title: str):
        self.buffer = io.BytesIO()
        self.c = Canvas(
            self.buffer, pagesize=(PAGE_W, PAGE_H), pageCompression=1, initialFontName=FONT, initialFontSize=10
        )
        self.c.setTitle(title)
        self.c.setAuthor("Killer Sudoku Book Generator")
        self.c.setSubject("Killer sudoku puzzles with solutions")
        self.page = 1

    def finish_page(self, numbered: bool = True) -> None:
        if numbered:
            frame = Frame(self.page)
            self.c.setFont(FONT, 9)
            self.c.setFillColor(black)
            self.c.drawCentredString(frame.center_x, PAGE_NUMBER_Y, str(self.page))
        self.c.showPage()
        self.page += 1

    def save(self) -> bytes:
        self.c.save()
        return self.buffer.getvalue()


# --------------------------------------------------------------- grid drawing
def _owner_grid(cages: list[dict]) -> list[list[int]]:
    owner = [[-1] * 9 for _ in range(9)]
    for k, cage in enumerate(cages):
        for r, col in cage["cells"]:
            owner[r][col] = k
    return owner


def draw_grid(
    c: Canvas,
    x: float,
    top: float,
    size: float,
    puzzle: dict,
    *,
    show_solution: bool = False,
    show_sums: bool = True,
) -> None:
    """Draw one killer sudoku with its top-left corner at (x, top)."""
    s = size / 9
    cages = puzzle["cages"]
    owner = _owner_grid(cages)

    def same(r: int, col: int, k: int) -> bool:
        return 0 <= r < 9 and 0 <= col < 9 and owner[r][col] == k

    # 1. thin cell lines
    c.setStrokeColor(GREY_LINE)
    c.setLineWidth(0.4)
    for i in range(1, 9):
        if i % 3:
            c.line(x + i * s, top, x + i * s, top - size)
            c.line(x, top - i * s, x + size, top - i * s)

    # 2. dashed cage outlines, inset from the cell edges
    d = s * 0.1  # inset
    c.setStrokeColor(black if show_sums else CAGE_LIGHT)  # solutions: cages only as a faint hint
    c.setLineWidth(0.7 if show_sums else 0.4)
    c.setDash(s * 0.08, s * 0.06)
    path = c.beginPath()

    def seg(x1, y1, x2, y2):
        path.moveTo(x1, y1)
        path.lineTo(x2, y2)

    for r in range(9):
        for col in range(9):
            k = owner[r][col]
            L, R = x + col * s, x + (col + 1) * s
            T, B = top - r * s, top - (r + 1) * s
            up, down = same(r - 1, col, k), same(r + 1, col, k)
            left, right = same(r, col - 1, k), same(r, col + 1, k)
            # straight sides: run to the cell edge where the cage continues
            if not up:
                seg(L if left else L + d, T - d, R if right else R - d, T - d)
            if not down:
                seg(L if left else L + d, B + d, R if right else R - d, B + d)
            if not left:
                seg(L + d, T if up else T - d, L + d, B if down else B + d)
            if not right:
                seg(R - d, T if up else T - d, R - d, B if down else B + d)
            # inner (concave) corners: both sides continue but the diagonal doesn't
            if up and left and not same(r - 1, col - 1, k):
                seg(L, T - d, L + d, T - d)
                seg(L + d, T - d, L + d, T)
            if up and right and not same(r - 1, col + 1, k):
                seg(R, T - d, R - d, T - d)
                seg(R - d, T - d, R - d, T)
            if down and left and not same(r + 1, col - 1, k):
                seg(L, B + d, L + d, B + d)
                seg(L + d, B + d, L + d, B)
            if down and right and not same(r + 1, col + 1, k):
                seg(R, B + d, R - d, B + d)
                seg(R - d, B + d, R - d, B)
    c.drawPath(path, stroke=1, fill=0)
    c.setDash()

    # 3. cage sums in the top-left cell of each cage, on a white patch
    if show_sums:
        fs = s * 0.22
        c.setFont(FONT_BOLD, fs)
        for cage in cages:
            r, col = min(tuple(cell) for cell in cage["cells"])
            label = str(cage["sum"])
            w = pdfmetrics.stringWidth(label, FONT_BOLD, fs)
            lx, ly = x + col * s + d * 0.6, top - r * s - d * 0.6 - fs
            c.setFillColor(white)
            c.rect(lx - 0.6, ly - fs * 0.18, w + 1.6, fs * 1.15, stroke=0, fill=1)
            c.setFillColor(black)
            c.drawString(lx + 0.2, ly + fs * 0.05, label)

    # 4. solution digits
    if show_solution:
        fs = s * 0.55
        c.setFont(FONT, fs)
        c.setFillColor(black)
        for r in range(9):
            for col in range(9):
                c.drawCentredString(
                    x + (col + 0.5) * s, top - (r + 0.5) * s - fs * 0.36, str(puzzle["solution"][r][col])
                )

    # 5. box lines and border on top of everything
    c.setStrokeColor(black)
    c.setLineWidth(1.6 if show_sums else 1.1)
    for i in (3, 6):
        c.line(x + i * s, top, x + i * s, top - size)
        c.line(x, top - i * s, x + size, top - i * s)
    c.setLineWidth(2.2 if show_sums else 1.4)
    c.rect(x, top - size, size, size, stroke=1, fill=0)


# ---------------------------------------------------------------------- pages
def _title_page(book: BookCanvas, title: str, level: str, count: int) -> None:
    c, f = book.c, Frame(book.page)
    c.setFillColor(black)
    c.setFont(FONT_BOLD, 26)
    y = f.top - 2.2 * inch
    for line in simpleSplit(title, FONT_BOLD, 26, f.width):
        c.drawCentredString(f.center_x, y, line)
        y -= 32
    c.setFont(FONT, 14)
    c.drawCentredString(f.center_x, y - 16, f"{count} {level} killer sudoku puzzles")
    c.setFont(FONT, 11)
    c.setFillColor(SOFT)
    c.drawCentredString(f.center_x, y - 36, "Every puzzle has exactly one solution · Solutions at the back")
    c.setFillColor(black)
    book.finish_page(numbered=False)


HOW_TO_PLAY = [
    ("The rules", [
        "Fill every row, column and 3×3 box with the digits 1 to 9, each exactly once.",
        "The dashed shapes are cages. The small number in a cage's corner is the sum "
        "of the digits inside it.",
        "A digit can never repeat inside a cage.",
        "There are no starting digits: everything follows from the cage sums.",
    ]),
    ("Useful tricks", [
        "Some sums have only one combination: a 2-cell 3 is always 1+2, a 2-cell 17 is "
        "always 8+9, a 3-cell 6 is always 1+2+3.",
        "Every row, column and box adds up to 45. If the cages inside a box cover all but "
        "one cell, that cell is 45 minus their total (the “rule of 45”).",
    ]),
    ("About the difficulty", [
        "Each puzzle was solved by a computer that only uses human techniques, simplest first. "
        "Easy needs only singles and cage combinations. Medium also needs innies/outies and "
        "naked pairs. Hard also needs cage permutations, pointing, hidden pairs, naked triples "
        "or multi-house rule of 45. No puzzle ever needs guessing.",
    ]),
]


def _how_to_play_page(book: BookCanvas) -> None:
    c, f = book.c, Frame(book.page)
    y = f.top - 6
    c.setFont(FONT_BOLD, 18)
    c.drawString(f.left, y - 18, "How to play")
    y -= 44
    for heading, paragraphs in HOW_TO_PLAY:
        c.setFont(FONT_BOLD, 11.5)
        c.drawString(f.left, y, heading)
        y -= 17
        c.setFont(FONT, 10)
        for text in paragraphs:
            lines = simpleSplit(text, FONT, 10, f.width - 12)
            c.drawString(f.left, y, "•")
            for line in lines:
                c.drawString(f.left + 12, y, line)
                y -= 13.5
            y -= 4
        y -= 10
    book.finish_page()


def _puzzle_page(book: BookCanvas, number: int, puzzle: dict, level: str, sol_page: int) -> None:
    c, f = book.c, Frame(book.page)
    c.setFillColor(black)
    c.setFont(FONT_BOLD, 20)
    c.drawCentredString(f.center_x, f.top - 22, f"Puzzle {number}")
    c.setFont(FONT, 9.5)
    c.setFillColor(SOFT)
    score = puzzle.get("difficulty", {}).get("score")
    meta = level + (f"  ·  difficulty score {score}" if score is not None else "")
    c.drawCentredString(f.center_x, f.top - 38, meta)
    c.setFillColor(black)

    grid_top = f.top - 60
    gx = f.center_x - PUZZLE_GRID / 2
    draw_grid(c, gx, grid_top, PUZZLE_GRID, puzzle)

    y = grid_top - PUZZLE_GRID - 34
    c.setFont(FONT, 9)
    c.setFillColor(SOFT)
    c.drawString(gx, y, "Time: ____________")
    c.drawRightString(gx + PUZZLE_GRID, y, f"Solution on page {sol_page}")
    c.setFillColor(black)
    book.finish_page()


def _solution_pages(book: BookCanvas, puzzles: list[dict]) -> dict[int, int]:
    """Returns {puzzle number: page number} so puzzle pages can point to it."""
    where: dict[int, int] = {}
    gap_x = 0.3 * inch
    label_h = 16
    row_h = SOLUTION_GRID + label_h + 0.22 * inch
    for start in range(0, len(puzzles), SOLUTIONS_PER_PAGE):
        c, f = book.c, Frame(book.page)
        top = f.top
        if start == 0:
            c.setFont(FONT_BOLD, 18)
            c.drawCentredString(f.center_x, top - 18, "Solutions")
        top -= 34
        block_w = 2 * SOLUTION_GRID + gap_x
        x0 = f.center_x - block_w / 2
        for j, puzzle in enumerate(puzzles[start : start + SOLUTIONS_PER_PAGE]):
            number = start + j + 1
            row, col = divmod(j, 2)
            x = x0 + col * (SOLUTION_GRID + gap_x)
            y = top - row * row_h
            c.setFont(FONT_BOLD, 10)
            c.drawString(x, y - 11, f"Puzzle {number}")
            draw_grid(c, x, y - label_h, SOLUTION_GRID, puzzle, show_solution=True, show_sums=False)
            where[number] = book.page
        book.finish_page()
    return where


# ------------------------------------------------------------------------ API
def render_book(puzzles: list[dict], *, title: str = "Killer Sudoku", level: str = "") -> bytes:
    """Build the whole book and return the PDF bytes.

    Puzzle pages say on which page their solution is. That page number is only
    known after the puzzles are laid out, so it is computed up front from the
    fixed layout (title + how-to + one page per puzzle).
    """
    if not puzzles:
        raise ValueError("a book needs at least one puzzle")
    level = level or str(puzzles[0].get("level", "")).capitalize()

    first_solution_page = 3 + len(puzzles)
    solution_page = {n: first_solution_page + (n - 1) // SOLUTIONS_PER_PAGE for n in range(1, len(puzzles) + 1)}

    book = BookCanvas(title)
    _title_page(book, title, level, len(puzzles))
    _how_to_play_page(book)
    for n, puzzle in enumerate(puzzles, start=1):
        _puzzle_page(book, n, puzzle, level, solution_page[n])
    actual = _solution_pages(book, puzzles)
    assert actual == solution_page, "solution page layout drifted"
    return book.save()

