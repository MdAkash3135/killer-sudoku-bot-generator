"""Exact solver used to PROVE uniqueness.

`count_solutions` explores every possibility and stops as soon as it has
found `limit` solutions. With limit=2:
    found 1 -> the whole search space was explored and no second
               solution exists  => the puzzle is unique  (this is the proof)
    found 2 -> not unique
    found 0 -> impossible puzzle

How it searches ("propagate, then guess"):
  1. Every cell keeps a set of candidate digits (a 9-bit mask).
  2. propagate() repeatedly removes impossible candidates:
       - a cage keeps only digits that appear in some combination of
         distinct digits with the right sum that fits its cells
       - the same for "virtual cages" from the rule of 45 (rule45.py);
         when their digits may repeat, only min/max sum bounds are used
       - a solved digit is removed from the rest of its row/col/box/cage
       - if a digit has only one possible cell in a row/col/box, place it
     If some cell ends up with no candidates, this branch is impossible.
  3. If cells are still open, pick the one with the fewest candidates,
     try each candidate in turn (on a copy) and repeat from step 2.
The search is complete: no branch is ever skipped, so "no second solution
found" really means "no second solution exists".
"""

from .common import ALL_DIGITS, HOUSES, bit, combos
from .rule45 import derive_groups


# Note: candidate masks are never 0 inside propagate() (we stop first), so
# "exactly one digit left" is written inline as:  not m & (m - 1)


def _range_mask(lo: int, hi: int) -> int:
    """Bitmask of digits lo..hi (clipped to 1..9)."""
    lo, hi = max(lo, 1), min(hi, 9)
    if lo > hi:
        return 0
    return ((1 << hi) - 1) & ~((1 << (lo - 1)) - 1)


def count_solutions(
    cages: list[list[int]],
    sums: list[int],
    givens: list[int] | None = None,
    limit: int = 2,
) -> tuple[int, list[list[int]]]:
    """Return (solutions found, capped at `limit`; the solutions as 81-digit lists).

    cages  - list of cages, each a list of cell indexes 0..80
    sums   - the sum of each cage (same order as `cages`)
    givens - optional 81 digits, 0 = empty
    """
    # "distinct" groups: real cages + virtual cages whose digits must differ
    distinct_groups = [(list(c), combos(len(c), s)) for c, s in zip(cages, sums)]
    # "bound" groups: virtual cages whose digits may repeat (only the sum is known)
    bound_groups = []
    for g in derive_groups(cages, sums):
        if g.distinct:
            distinct_groups.append((g.cells, combos(len(g.cells), g.total)))
        else:
            bound_groups.append((g.cells, g.total))

    cand = [ALL_DIGITS] * 81
    if givens:
        for i, d in enumerate(givens):
            if d:
                cand[i] = bit(d)

    found: list[list[int]] = []

    def propagate(cand: list[int]) -> bool:
        """Shrink candidates in place. Returns False on a contradiction."""
        changed = True
        while changed:
            changed = False

            # --- sum bounds for virtual cages that may repeat digits
            for cells, total in bound_groups:
                lo = hi = 0
                for c in cells:
                    m = cand[c]
                    lo += (m & -m).bit_length()
                    hi += m.bit_length()
                if lo > total or hi < total:
                    return False
                for c in cells:
                    m = cand[c]
                    if not m & (m - 1):
                        continue
                    others_lo = lo - (m & -m).bit_length()
                    others_hi = hi - m.bit_length()
                    new = m & _range_mask(total - others_hi, total - others_lo)
                    if new != m:
                        if not new:
                            return False
                        cand[c] = new
                        changed = True

            # --- cage rule: digits must come from a valid sum combination
            for cells, options in distinct_groups:
                solved = 0
                for c in cells:
                    m = cand[c]
                    if not m & (m - 1):
                        if solved & m:  # same digit twice in one cage
                            return False
                        solved |= m
                usable = 0
                for combo in options:
                    if solved & ~combo:
                        continue
                    for c in cells:
                        if not cand[c] & combo:
                            break
                    else:
                        usable |= combo
                if not usable:
                    return False
                for c in cells:
                    m = cand[c]
                    new = m & usable if not m & (m - 1) else m & usable & ~solved
                    if new != m:
                        if not new:
                            return False
                        cand[c] = new
                        changed = True

            # --- house rule: rows, columns, boxes hold 1..9 exactly once
            for house in HOUSES:
                solved = 0
                for c in house:
                    m = cand[c]
                    if not m & (m - 1):
                        if solved & m:
                            return False
                        solved |= m
                once = twice = 0
                for c in house:
                    m = cand[c]
                    if m & (m - 1) and m & solved:
                        m &= ~solved
                        if not m:
                            return False
                        cand[c] = m
                        changed = True
                    twice |= once & m
                    once |= m
                if once != ALL_DIGITS:  # some digit has nowhere to go
                    return False
                hidden = once & ~twice & ~solved  # digits with exactly one spot
                if hidden:
                    for c in house:
                        m = cand[c] & hidden
                        if m:
                            if m & (m - 1):  # one cell needs two digits
                                return False
                            cand[c] = m
                            changed = True
        return True

    def search(cand: list[int]) -> bool:
        """Returns True when enough solutions were found (stop searching)."""
        if not propagate(cand):
            return False
        best, best_n = -1, 10
        for i in range(81):
            n = cand[i].bit_count()
            if 1 < n < best_n:
                best, best_n = i, n
                if n == 2:
                    break
        if best == -1:  # every cell has exactly one digit -> a solution
            found.append([m.bit_length() for m in cand])
            return len(found) >= limit
        m = cand[best]
        while m:
            low = m & -m
            m ^= low
            nxt = cand.copy()
            nxt[best] = low
            if search(nxt):
                return True
        return False

    search(cand)
    return len(found), found
