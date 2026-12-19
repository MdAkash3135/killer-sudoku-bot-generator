"""Public API: generate(level, seed) and verify(puzzle).

generate() pipeline
-------------------
  rng = Random(level + seed)                 same seed -> same puzzle
  1. solution  = full_grid(rng)              random finished sudoku
  2. cages     = build_cages(solution, rng)  cut into cages, sums from solution
  3. make unique:
        count_solutions(limit=2)
        2 found -> split a cage where the two solutions differ, repeat
  4. fit the level:
        logic solver limited to the level's techniques gets stuck
        -> split a cage where it got stuck (more info = easier), repeat
        hardest technique actually used is below the level (too easy)
        -> throw it away, next attempt
  5. return a JSON-ready dict

Splitting a cage only ever ADDS information, so a unique puzzle stays unique.
"""

import random

from .cages import build_cages, split_cage
from .common import neighbours
from .grid import full_grid
from .logic import grade
from .solver import count_solutions

LEVELS = ("easy", "medium", "hard")
TIER_OF_LEVEL = {"easy": 1, "medium": 2, "hard": 3}
MAX_ATTEMPTS = 200
MAX_SINGLE_CELL_CAGES = 3  # a 1-cell cage gives its digit away, so keep them rare


# --------------------------------------------------------------------------- generate
def generate(level: str, seed: int) -> dict:
    """Make one killer sudoku with exactly one solution at the requested level."""
    level = str(level).lower()
    if level not in LEVELS:
        raise ValueError(f"level must be one of {LEVELS}, got {level!r}")
    target = TIER_OF_LEVEL[level]
    rng = random.Random(f"killer-sudoku:{level}:{int(seed)}")
    print(rng)
    print(f"Generating {level} puzzle for seed {seed}...")

    for _ in range(MAX_ATTEMPTS):
        solution = full_grid(rng)
        cages = build_cages(solution, rng, level)
        cages = _make_unique(cages, solution)
        cages = _simplify_to(cages, solution, target)
        if cages is None or sum(len(c) == 1 for c in cages) > MAX_SINGLE_CELL_CAGES:
            continue
        report = grade(cages, _sums(cages, solution))
        if report["solved"] and report["max_tier"] == target:
            assert report["logic_solution"] == solution  # logic never contradicts the answer
            return _to_dict(level, int(seed), cages, solution, report)

    raise RuntimeError(f"could not build a {level} puzzle for seed {seed}")


def _sums(cages: list[list[int]], solution: list[int]) -> list[int]:
    return [sum(solution[c] for c in cage) for cage in cages]


def _split(cages: list[list[int]], k: int, focus: int) -> list[list[int]]:
    a, b = split_cage(cages[k], focus)
    return cages[:k] + [a, b] + cages[k + 1 :]


def _make_unique(cages: list[list[int]], solution: list[int]) -> list[list[int]]:
    while True:
        count, found = count_solutions(cages, _sums(cages, solution), limit=2)
        if count == 1:
            return cages
        other = next(s for s in found if s != solution)
        diff = [i for i in range(81) if other[i] != solution[i]]
        # split the biggest cage that contains a cell where the solutions disagree
        k = max(
            (k for k, cage in enumerate(cages) if len(cage) > 1 and any(c in cage for c in diff)),
            key=lambda k: (len(cages[k]), -k),
        )
        focus = next(c for c in diff if c in cages[k])
        cages = _split(cages, k, focus)


def _simplify_to(cages: list[list[int]], solution: list[int], target: int) -> list[list[int]] | None:
    """Split cages until a solver limited to `target`-tier techniques finishes.

    Only cages of 4+ cells are split, so no 1-cell cage (a given-away digit)
    is created. Returns None if that is not enough -> caller tries a new layout.
    """
    while True:
        report = grade(cages, _sums(cages, solution), max_tier=target)
        if report["solved"]:
            return cages
        stuck = set(report["stuck_cells"])
        candidates = [k for k, cage in enumerate(cages) if len(cage) >= 4 and stuck & set(cage)]
        if not candidates:
            return None
        k = max(candidates, key=lambda k: (len(cages[k]), len(stuck & set(cages[k])), -k))
        focus = min(stuck & set(cages[k]))
        cages = _split(cages, k, focus)


def _to_dict(level: str, seed: int, cages: list[list[int]], solution: list[int], report: dict) -> dict:
    ordered = sorted(cages, key=lambda cage: min(cage))
    return {
        "level": level,
        "seed": seed,
        "grid": [[0] * 9 for _ in range(9)],  # no given digits: cages only
        "cages": [
            {"cells": [[c // 9, c % 9] for c in cage], "sum": sum(solution[c] for c in cage)}
            for cage in ordered
        ],
        "solution": [solution[r * 9 : r * 9 + 9] for r in range(9)],
        "difficulty": {
            "level": report["level"],
            "score": report["score"],
            "max_tier": report["max_tier"],
            "techniques": report["techniques"],
        },
    }


# ----------------------------------------------------------------------------- verify
def verify(puzzle: dict) -> bool:
    """True only if the puzzle is well-formed and has exactly one solution.

    The cages are re-solved from scratch (the stored solution is NOT trusted);
    if a solution is stored it must equal the unique one found.
    """
    try:
        cages, sums, givens = _parse(puzzle)
    except (KeyError, TypeError, ValueError):
        return False
    count, found = count_solutions(cages, sums, givens, limit=2)
    if count != 1:
        return False
    stored = puzzle.get("solution")
    if stored is not None and [d for row in stored for d in row] != found[0]:
        return False
    return True


def _parse(puzzle: dict) -> tuple[list[list[int]], list[int], list[int]]:
    """Check the structure and convert to internal form. Raises ValueError if invalid."""
    owner = [-1] * 81
    cages, sums = [], []
    for k, cage in enumerate(puzzle["cages"]):
        cells = []
        for r, c in cage["cells"]:
            if not (0 <= r < 9 and 0 <= c < 9):
                raise ValueError("cell outside the grid")
            i = r * 9 + c
            if owner[i] != -1:
                raise ValueError("cell in two cages")
            owner[i] = k
            cells.append(i)
        if not 1 <= len(cells) <= 9 or not isinstance(cage["sum"], int):
            raise ValueError("bad cage")
        if not _connected(cells):
            raise ValueError("cage cells are not joined by sides")
        cages.append(cells)
        sums.append(cage["sum"])
    if -1 in owner:
        raise ValueError("some cells are not in any cage")

    givens = [0] * 81
    grid = puzzle.get("grid")
    if grid is not None:
        if len(grid) != 9 or any(len(row) != 9 for row in grid):
            raise ValueError("grid must be 9x9")
        givens = [d for row in grid for d in row]
        if any(not isinstance(d, int) or not 0 <= d <= 9 for d in givens):
            raise ValueError("grid digits must be 0..9")
    return cages, sums, givens


def _connected(cells: list[int]) -> bool:
    members = set(cells)
    seen = {cells[0]}
    stack = [cells[0]]
    while stack:
        for n in neighbours(stack.pop()):
            if n in members and n not in seen:
                seen.add(n)
                stack.append(n)
    return seen == members
