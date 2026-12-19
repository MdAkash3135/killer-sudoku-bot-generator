"""Step 1 of generation: build a random, complete, valid 9x9 sudoku grid."""

import random

from .common import PEERS


def full_grid(rng: random.Random) -> list[int]:
    """Return 81 digits forming a valid finished sudoku.

    Plain backtracking: fill cells left-to-right, trying digits in a
    shuffled order. The shuffle uses `rng`, so the same seed always
    gives the same grid.
    """
    grid = [0] * 81

    def fill(i: int) -> bool:
        if i == 81:
            return True
        digits = list(range(1, 10))
        rng.shuffle(digits)
        used = {grid[p] for p in PEERS[i]}
        for d in digits:
            if d not in used:
                grid[i] = d
                if fill(i + 1):
                    return True
        grid[i] = 0
        return False

    fill(0)
    return grid
