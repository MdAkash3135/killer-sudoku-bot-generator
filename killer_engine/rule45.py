"""The "rule of 45": extra sum constraints derived from the cage layout.

Every row, column and box holds 1..9, which adds up to 45. So for any
region made of whole houses (e.g. rows 0-1 = 90):

  innies:  sum(cells of the region NOT covered by cages lying fully inside)
           = 45 * houses - sum(cages lying fully inside)
  outies:  sum(cells of overlapping cages that stick OUT of the region)
           = sum(all cages touching the region) - 45 * houses

Each result is a new "virtual cage": a group of cells with a known sum.
If all its cells are in one row/col/box/cage, its digits are also all
different, so it works exactly like a real cage.

Used by both solvers: the exact solver (speed) and the logic solver
(where using it counts as a medium technique).
"""

from functools import lru_cache

from .common import BOXES, COLS, ROWS, box_of, col_of, row_of


class Group:
    """A set of cells whose digits add up to `total`."""

    __slots__ = ("cells", "total", "distinct", "houses")

    def __init__(self, cells: list[int], total: int, distinct: bool, houses: int):
        self.cells = cells
        self.total = total
        self.distinct = distinct  # True -> digits must all differ
        self.houses = houses  # how many houses the region used (1 = simple)


def _regions() -> list[tuple[frozenset[int], int]]:
    """Regions made of whole houses: single boxes, and runs of adjacent rows/cols."""
    out = [(frozenset(b), 1) for b in BOXES]
    for lines in (ROWS, COLS):
        for start in range(9):
            for end in range(start, 9):
                cells = frozenset(c for line in lines[start : end + 1] for c in line)
                out.append((cells, end - start + 1))
    return out


REGIONS = _regions()


def _same_house(cells: list[int], cage_sets: list[frozenset[int]]) -> bool:
    if len({row_of(c) for c in cells}) == 1:
        return True
    if len({col_of(c) for c in cells}) == 1:
        return True
    if len({box_of(c) for c in cells}) == 1:
        return True
    s = set(cells)
    return any(s <= cage for cage in cage_sets)


def derive_groups(cages: list[list[int]], sums: list[int], max_size: int = 9) -> list[Group]:
    return list(_derive(tuple(tuple(c) for c in cages), tuple(sums), max_size))


@lru_cache(maxsize=64)
def _derive(cages: tuple[tuple[int, ...], ...], sums: tuple[int, ...], max_size: int) -> tuple[Group, ...]:
    cage_sets = [frozenset(c) for c in cages]
    seen: set[frozenset[int]] = {s for s in cage_sets}
    groups: list[Group] = []

    def add(cells: set[int], total: int, houses: int) -> None:
        key = frozenset(cells)
        if not cells or len(cells) > max_size or key in seen:
            return
        seen.add(key)
        ordered = sorted(cells)
        groups.append(Group(ordered, total, _same_house(ordered, cage_sets), houses))

    for region, houses in REGIONS:
        inside = [k for k, s in enumerate(cage_sets) if s <= region]
        touching = [k for k, s in enumerate(cage_sets) if s & region]
        covered = set().union(*(cage_sets[k] for k in inside)) if inside else set()
        # innies
        add(set(region) - covered, 45 * houses - sum(sums[k] for k in inside), houses)
        # outies
        sticking_out = set().union(*(cage_sets[k] for k in touching)) - region
        add(sticking_out, sum(sums[k] for k in touching) - 45 * houses, houses)

    groups.sort(key=lambda g: (g.houses, len(g.cells), g.cells))
    return tuple(groups)
