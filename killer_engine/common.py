"""Shared helpers: cell indexing, houses, and cage-sum combinations.

Cells are numbered 0..80 internally (index = row * 9 + col).
Digits are stored as bitmasks: digit d  <->  bit (1 << (d - 1)).
So the mask 0b000000101 means "digits 1 and 3".
"""

from functools import lru_cache

ALL_DIGITS = 0x1FF  # bits for digits 1..9


def bit(d: int) -> int:
    return 1 << (d - 1)


def digits_of(mask: int) -> list[int]:
    return [d for d in range(1, 10) if mask & bit(d)]


def popcount(mask: int) -> int:
    return mask.bit_count()


def row_of(i: int) -> int:
    return i // 9


def col_of(i: int) -> int:
    return i % 9


def box_of(i: int) -> int:
    return (i // 27) * 3 + (i % 9) // 3


# The 27 "houses": 9 rows, 9 columns, 9 boxes. Each must contain 1..9 once.
ROWS = [[r * 9 + c for c in range(9)] for r in range(9)]
COLS = [[r * 9 + c for r in range(9)] for c in range(9)]
BOXES = [[i for i in range(81) if box_of(i) == b] for b in range(9)]
HOUSES = ROWS + COLS + BOXES

# PEERS[i] = every other cell that shares a row, column or box with cell i.
PEERS = [
    sorted({j for h in HOUSES if i in h for j in h} - {i}) for i in range(81)
]


def neighbours(i: int) -> list[int]:
    """Cells sharing a side with cell i (up, down, left, right)."""
    r, c = divmod(i, 9)
    out = []
    if r > 0:
        out.append(i - 9)
    if r < 8:
        out.append(i + 9)
    if c > 0:
        out.append(i - 1)
    if c < 8:
        out.append(i + 1)
    return out


@lru_cache(maxsize=None)
def combos(size: int, total: int, allowed: int = ALL_DIGITS) -> tuple[int, ...]:
    """All sets of `size` different digits (taken from `allowed`) adding up to `total`.

    Returned as bitmasks.  Example: combos(2, 3) -> (0b11,)  i.e. {1, 2}.
    """
    result = []

    def walk(start: int, left: int, remaining: int, mask: int) -> None:
        if left == 0:
            if remaining == 0:
                result.append(mask)
            return
        for d in range(start, 10):
            if d > remaining:
                break
            if allowed & bit(d):
                walk(d + 1, left - 1, remaining - d, mask | bit(d))

    walk(1, size, total, 0)
    return tuple(result)


@lru_cache(maxsize=None)
def combo_digits(size: int, total: int, allowed: int = ALL_DIGITS) -> int:
    """Union of every digit that appears in at least one valid combination."""
    mask = 0
    for m in combos(size, total, allowed):
        mask |= m
    return mask
