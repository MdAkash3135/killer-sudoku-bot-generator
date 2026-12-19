"""Difficulty grading: solve the puzzle the way a human would.

The logic solver never guesses. It only uses named techniques, and it
always tries the simplest one first. After each successful step it starts
again from the simplest technique. When the grid is full we know exactly
which techniques were *needed*, and that decides the level:

    tier 1 (Easy)    naked single, hidden single, cage combinations,
                     rule of 45 leaving ONE cell in a row/col/box
    tier 2 (Medium)  rule of 45 leaving several cells, naked pairs
    tier 3 (Hard)    cage permutations, pointing/claiming, hidden pairs,
                     naked triples, rule of 45 over several rows/cols
    tier 4           logic gets stuck -> would need guessing (rejected)

level = hardest tier used.  score = sum(weight x times used).
"""

from collections import Counter
from itertools import combinations

from .common import ALL_DIGITS, BOXES, COLS, HOUSES, PEERS, ROWS, bit, combos, digits_of
from .rule45 import Group, derive_groups

# name -> (tier, weight)
TECHNIQUES = {
    "naked_single": (1, 1),
    "hidden_single": (1, 1),
    "cage_combination": (1, 2),
    "rule45_one_cell": (1, 3),
    "innies_outies": (2, 6),
    "naked_pair": (2, 6),
    "cage_permutation": (3, 12),
    "pointing": (3, 12),
    "hidden_pair": (3, 15),
    "naked_triple": (3, 15),
    "multi_house_45": (3, 20),
}
LEVEL_BY_TIER = {1: "easy", 2: "medium", 3: "hard"}


def _single(mask: int) -> bool:
    return mask != 0 and mask & (mask - 1) == 0


class Contradiction(Exception):
    pass


class LogicSolver:
    def __init__(
        self,
        cages: list[list[int]],
        sums: list[int],
        givens: list[int] | None = None,
        max_tier: int = 3,
    ):
        self.order = [t for t in self.ORDER if TECHNIQUES[t][0] <= max_tier]
        self.cages = [list(c) for c in cages]
        self.sums = list(sums)
        self.cage_of = [0] * 81
        for k, cage in enumerate(self.cages):
            for c in cage:
                self.cage_of[c] = k
        self.cage_combos = [combos(len(c), s) for c, s in zip(self.cages, self.sums)]
        groups = derive_groups(self.cages, self.sums)
        self.one_cell = [g for g in groups if g.houses == 1 and len(g.cells) == 1]
        self.one_house = [g for g in groups if g.houses == 1 and len(g.cells) > 1]
        self.many_houses = [g for g in groups if g.houses > 1]

        self.cand = [ALL_DIGITS] * 81
        self.placed = [False] * 81
        self.used = Counter()
        if givens:
            for i, d in enumerate(givens):
                if d:
                    self._place(i, d)

    # ------------------------------------------------------------------ helpers
    def _place(self, i: int, d: int) -> None:
        b = bit(d)
        if not self.cand[i] & b:
            raise Contradiction
        self.cand[i] = b
        self.placed[i] = True
        for p in PEERS[i]:
            self._remove(p, b)
        for p in self.cages[self.cage_of[i]]:
            if p != i:
                self._remove(p, b)

    def _remove(self, i: int, mask: int) -> bool:
        new = self.cand[i] & ~mask
        if new == self.cand[i]:
            return False
        if not new:
            raise Contradiction
        self.cand[i] = new
        return True

    def _restrict(self, i: int, mask: int) -> bool:
        return self._remove(i, ~mask & ALL_DIGITS)

    def _filter_distinct(self, cells: list[int], options) -> bool:
        """Keep only digits that appear in a sum-combination fitting these cells."""
        usable = 0
        for combo in options:
            if all(self.cand[c] & combo for c in cells):
                usable |= combo
        changed = False
        for c in cells:
            changed |= self._restrict(c, usable)
        return changed

    def _filter_bounds(self, g: Group) -> bool:
        """For groups that may repeat digits: use min/max sum bounds."""
        lo = sum((self.cand[c] & -self.cand[c]).bit_length() for c in g.cells)
        hi = sum(self.cand[c].bit_length() for c in g.cells)
        changed = False
        for c in g.cells:
            m = self.cand[c]
            low = g.total - (hi - m.bit_length())
            high = g.total - (lo - (m & -m).bit_length())
            allowed = sum(bit(d) for d in range(max(low, 1), min(high, 9) + 1))
            changed |= self._restrict(c, allowed)
        return changed

    def _filter_group(self, g: Group) -> bool:
        if g.distinct:
            return self._filter_distinct(g.cells, combos(len(g.cells), g.total))
        return self._filter_bounds(g)

    # --------------------------------------------------------------- techniques
    def naked_single(self) -> bool:
        for i in range(81):
            if not self.placed[i] and _single(self.cand[i]):
                self._place(i, self.cand[i].bit_length())
                return True
        return False

    def _required(self, k: int) -> int:
        """Digits that every still-possible combination of cage k contains."""
        required = ALL_DIGITS
        found = False
        for m in self.cage_combos[k]:
            if all(self.cand[c] & m for c in self.cages[k]):
                required &= m
                found = True
        if not found:
            raise Contradiction
        return required

    def hidden_single(self) -> bool:
        # a digit with only one possible cell in a row / column / box
        for house in HOUSES:
            for d in range(1, 10):
                spots = [c for c in house if self.cand[c] & bit(d)]
                if len(spots) == 1 and not self.placed[spots[0]]:
                    self._place(spots[0], d)
                    return True
        # killer version: a digit the cage must contain, with only one possible cell
        for k, cells in enumerate(self.cages):
            if all(self.placed[c] for c in cells):
                continue
            for d in digits_of(self._required(k)):
                spots = [c for c in cells if self.cand[c] & bit(d)]
                if len(spots) == 1 and not self.placed[spots[0]]:
                    self._place(spots[0], d)
                    return True
        return False

    def cage_combination(self) -> bool:
        return any(self._filter_distinct(cells, opts) for cells, opts in zip(self.cages, self.cage_combos))

    def rule45_one_cell(self) -> bool:
        """Row/col/box = 45; cages inside cover all but one cell -> that cell is known."""
        for g in self.one_cell:
            c = g.cells[0]
            if not self.placed[c] and 1 <= g.total <= 9:
                self._place(c, g.total)
                return True
        return False

    def innies_outies(self) -> bool:
        return any(self._filter_group(g) for g in self.one_house)

    def multi_house_45(self) -> bool:
        return any(self._filter_group(g) for g in self.many_houses)

    def _naked_subset(self, size: int) -> bool:
        for house in HOUSES:
            open_cells = [c for c in house if not self.placed[c] and self.cand[c].bit_count() <= size]
            for group in combinations(open_cells, size):
                union = 0
                for c in group:
                    union |= self.cand[c]
                if union.bit_count() == size:
                    changed = False
                    for c in house:
                        if c not in group:
                            changed |= self._remove(c, union)
                    if changed:
                        return True
        return False

    def naked_pair(self) -> bool:
        return self._naked_subset(2)

    def naked_triple(self) -> bool:
        return self._naked_subset(3)

    def hidden_pair(self) -> bool:
        for house in HOUSES:
            where = {d: [c for c in house if self.cand[c] & bit(d)] for d in range(1, 10)}
            pairs = [d for d in where if len(where[d]) == 2]
            for d1, d2 in combinations(pairs, 2):
                if where[d1] == where[d2]:
                    keep = bit(d1) | bit(d2)
                    if any(self._restrict(c, keep) for c in where[d1]):
                        return True
        return False

    def pointing(self) -> bool:
        """Box/line interactions, plus the killer version for cages:
        if a digit must be in a cage and all its spots there share a house,
        it can't appear elsewhere in that house."""
        for box in BOXES:
            for line_set in (ROWS, COLS):
                for line in line_set:
                    inter = set(box) & set(line)
                    if not inter:
                        continue
                    for d in range(1, 10):
                        b = bit(d)
                        in_box = {c for c in box if self.cand[c] & b}
                        in_line = {c for c in line if self.cand[c] & b}
                        changed = False
                        if in_box and in_box <= inter:  # pointing
                            changed |= any([self._remove(c, b) for c in line if c not in inter])
                        if in_line and in_line <= inter:  # claiming
                            changed |= any([self._remove(c, b) for c in box if c not in inter])
                        if changed:
                            return True
        for k, cells in enumerate(self.cages):
            for d in digits_of(self._required(k)):
                spots = {c for c in cells if self.cand[c] & bit(d)}
                for house in HOUSES:
                    if spots <= set(house):
                        if any([self._remove(c, bit(d)) for c in house if c not in cells]):
                            return True
        return False

    def cage_permutation(self) -> bool:
        """Try every real arrangement of digits in a cage; keep what can occur."""
        for cells, total in zip(self.cages, self.sums):
            if all(self.placed[c] for c in cells) or len(cells) > 6:
                continue
            seen = [0] * len(cells)

            def walk(k: int, used: int, left: int) -> None:
                if k == len(cells):
                    if left == 0:
                        for j, c in enumerate(cells):
                            seen[j] |= cur[j]
                    return
                for d in digits_of(self.cand[cells[k]] & ~used):
                    if d <= left:
                        cur[k] = bit(d)
                        walk(k + 1, used | bit(d), left - d)

            cur = [0] * len(cells)
            walk(0, 0, total)
            if any([self._restrict(c, seen[j]) for j, c in enumerate(cells)]):
                return True
        return False

    # ----------------------------------------------------------------- driver
    ORDER = [
        "naked_single",
        "hidden_single",
        "cage_combination",
        "rule45_one_cell",
        "innies_outies",
        "naked_pair",
        "cage_permutation",
        "pointing",
        "hidden_pair",
        "naked_triple",
        "multi_house_45",
    ]

    def solve(self) -> bool:
        """Run techniques until solved (True) or stuck (False)."""
        while not all(self.placed):
            for name in self.order:
                if getattr(self, name)():
                    self.used[name] += 1
                    break
            else:
                return False
        return True

    def solution(self) -> list[int]:
        return [m.bit_length() for m in self.cand]


def grade(
    cages: list[list[int]],
    sums: list[int],
    givens: list[int] | None = None,
    max_tier: int = 3,
) -> dict:
    """Solve with techniques up to `max_tier` and report what was needed.

    Returns {'level', 'max_tier', 'score', 'solved', 'techniques',
             'logic_solution', 'stuck_cells'}.
    """
    solver = LogicSolver(cages, sums, givens, max_tier)
    try:
        solved = solver.solve()
    except Contradiction:
        solved = False
    max_tier = max((TECHNIQUES[t][0] for t in solver.used), default=1)
    if not solved:
        max_tier = 4
    score = sum(TECHNIQUES[t][1] * n for t, n in solver.used.items())
    return {
        "level": LEVEL_BY_TIER.get(max_tier, "unsolvable_by_logic"),
        "max_tier": max_tier,
        "score": score,
        "solved": solved,
        "techniques": {t: solver.used[t] for t in TECHNIQUES if solver.used[t]},
        "logic_solution": solver.solution() if solved else None,
        "stuck_cells": [i for i in range(81) if not solver.placed[i]],
    }
