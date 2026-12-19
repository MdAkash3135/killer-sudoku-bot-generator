"""Step 2 of generation: cut the solved grid into cages.

A cage is a group of cells joined by shared sides, with no repeated digit.
Every cell belongs to exactly one cage.
"""

import random
from collections import deque

from .common import neighbours

# How likely each cage size is, per level: {size: weight}.
# Bigger cages carry less information, so they tend to need harder logic.
# This only *steers* the generator; the real level is decided afterwards by
# the logic solver (see logic.py).
CAGE_SIZE_WEIGHTS = {
    "easy": {2: 5, 3: 4, 4: 1},
    "medium": {2: 3, 3: 4, 4: 3, 5: 1},
    "hard": {2: 2, 3: 3, 4: 3, 5: 2, 6: 1},
}
MAX_CAGE_SIZE = 6


def _pick_size(rng: random.Random, weights: dict[int, int]) -> int:
    sizes = sorted(weights)
    return rng.choices(sizes, weights=[weights[s] for s in sizes])[0]


def build_cages(solution: list[int], rng: random.Random, level: str) -> list[list[int]]:
    """Grow cages over the grid. Returns a list of cages (each a sorted list of cells)."""
    weights = CAGE_SIZE_WEIGHTS[level]
    owner = [-1] * 81
    cages: list[list[int]] = []

    for start in range(81):  # scan row by row; growth direction is random
        if owner[start] != -1:
            continue
        target = _pick_size(rng, weights)
        cage = [start]
        digits = {solution[start]}
        owner[start] = len(cages)
        while len(cage) < target:
            # Free side-neighbours whose digit is not already in this cage.
            frontier = sorted(
                {
                    n
                    for c in cage
                    for n in neighbours(c)
                    if owner[n] == -1 and solution[n] not in digits
                }
            )
            if not frontier:
                break
            nxt = rng.choice(frontier)
            cage.append(nxt)
            digits.add(solution[nxt])
            owner[nxt] = len(cages)
        cages.append(cage)

    _absorb_single_cells(cages, owner, solution)
    return [sorted(c) for c in cages if c]


def _absorb_single_cells(cages: list[list[int]], owner: list[int], solution: list[int]) -> None:
    """A 1-cell cage simply gives the digit away, so merge it into a
    neighbouring cage when that keeps the 'no repeated digit' rule."""
    for idx, cage in enumerate(cages):
        if len(cage) != 1:
            continue
        cell = cage[0]
        options = sorted(
            {owner[n] for n in neighbours(cell) if owner[n] != idx},
            key=lambda k: (len(cages[k]), k),
        )
        for k in options:
            if len(cages[k]) < MAX_CAGE_SIZE and solution[cell] not in {solution[c] for c in cages[k]}:
                cages[k].append(cell)
                owner[cell] = k
                cages[idx] = []
                break


def split_cage(cage: list[int], focus: int) -> tuple[list[int], list[int]]:
    """Split one cage into two connected pieces.

    Used when a puzzle has more than one solution: smaller cages give the
    solver more information. We build a spanning tree (BFS from `focus`)
    and cut the tree edge that makes the two halves most equal in size;
    cutting one edge of a tree always leaves two connected parts.
    """
    members = set(cage)
    parent = {focus: None}
    order = [focus]
    queue = deque([focus])
    while queue:
        c = queue.popleft()
        for n in sorted(neighbours(c)):
            if n in members and n not in parent:
                parent[n] = c
                order.append(n)
                queue.append(n)

    # subtree sizes, children before parents
    size = {c: 1 for c in order}
    for c in reversed(order[1:]):
        size[parent[c]] += size[c]

    # cut the edge (c -> parent[c]) giving the most balanced split
    best = min(order[1:], key=lambda c: (abs(len(cage) - 2 * size[c]), c))
    part = set()
    stack = [best]
    while stack:
        c = stack.pop()
        part.add(c)
        stack.extend(k for k in order if parent[k] == c)
    other = sorted(members - part)
    return sorted(part), other
