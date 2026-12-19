"""Tests for killer_engine.

Run:  pytest            (more puzzles: KILLER_TEST_SEEDS=50 pytest)

The structural checks below are written independently of the engine,
so a bug in the engine can't hide itself.
"""

import json
import os

import pytest

from killer_engine import generate, verify

SEEDS = range(int(os.environ.get("KILLER_TEST_SEEDS", "5")))
LEVELS = ["easy", "medium", "hard"]


@pytest.fixture(scope="module")
def puzzles():
    return {(lvl, s): generate(lvl, s) for lvl in LEVELS for s in SEEDS}


def all_cases():
    return [(lvl, s) for lvl in LEVELS for s in SEEDS]


# ------------------------------------------------------------ the main promise
@pytest.mark.parametrize("level,seed", all_cases())
def test_exactly_one_solution(puzzles, level, seed):
    assert verify(puzzles[level, seed])


@pytest.mark.parametrize("level,seed", all_cases())
def test_cages_are_valid(puzzles, level, seed):
    p = puzzles[level, seed]
    sol = p["solution"]

    # every one of the 81 cells is in exactly one cage
    cells = [tuple(cell) for cage in p["cages"] for cell in cage["cells"]]
    assert sorted(cells) == [(r, c) for r in range(9) for c in range(9)]

    for cage in p["cages"]:
        digits = [sol[r][c] for r, c in cage["cells"]]
        assert len(set(digits)) == len(digits), "repeated digit in a cage"
        assert sum(digits) == cage["sum"], "cage sum does not match"
        assert _connected(cage["cells"]), "cage cells must share sides"


@pytest.mark.parametrize("level,seed", all_cases())
def test_solution_is_a_valid_sudoku(puzzles, level, seed):
    sol = puzzles[level, seed]["solution"]
    full = set(range(1, 10))
    for i in range(9):
        assert set(sol[i]) == full
        assert {sol[r][i] for r in range(9)} == full
    for br in (0, 3, 6):
        for bc in (0, 3, 6):
            assert {sol[br + r][bc + c] for r in range(3) for c in range(3)} == full


@pytest.mark.parametrize("level,seed", all_cases())
def test_difficulty_matches_request(puzzles, level, seed):
    d = puzzles[level, seed]["difficulty"]
    assert d["level"] == level
    assert d["score"] > 0


# ------------------------------------------------------------------ the API
def test_same_seed_gives_same_puzzle():
    assert generate("medium", 7) == generate("medium", 7)


def test_different_seeds_give_different_puzzles(puzzles):
    grids = {json.dumps(p["solution"]) for p in puzzles.values()}
    assert len(grids) == len(puzzles)


def test_output_is_json_ready(puzzles):
    p = puzzles["easy", 0]
    assert json.loads(json.dumps(p)) == p
    assert set(p) >= {"grid", "cages", "solution", "difficulty"}


def test_unknown_level_is_rejected():
    with pytest.raises(ValueError):
        generate("impossible", 1)


# -------------------------------------------------- verify() must say False too
def test_verify_rejects_wrong_stored_solution(puzzles):
    p = json.loads(json.dumps(puzzles["easy", 0]))
    p["solution"][0][0], p["solution"][0][1] = p["solution"][0][1], p["solution"][0][0]
    assert not verify(p)


def test_verify_rejects_puzzle_with_many_solutions():
    # each row as one 9-cell cage of sum 45 -> any valid sudoku fits
    p = {"cages": [{"cells": [[r, c] for c in range(9)], "sum": 45} for r in range(9)]}
    assert not verify(p)


def test_verify_rejects_impossible_puzzle(puzzles):
    p = json.loads(json.dumps(puzzles["medium", 0]))
    p["cages"][0]["sum"] += 1
    p.pop("solution")
    assert not verify(p)


def test_verify_rejects_missing_cell(puzzles):
    p = json.loads(json.dumps(puzzles["easy", 0]))
    p["cages"][0]["cells"].pop()
    assert not verify(p)


def test_verify_rejects_disconnected_cage():
    cages = [{"cells": [[r, c]], "sum": 1} for r in range(9) for c in range(9)]
    cages[0] = {"cells": [[0, 0], [8, 8]], "sum": 3}
    del cages[-1]
    assert not verify({"cages": cages})


# ------------------------------------------------------------------- helpers
def _connected(cells):
    cells = {tuple(c) for c in cells}
    start = next(iter(cells))
    seen, stack = {start}, [start]
    while stack:
        r, c = stack.pop()
        for n in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
            if n in cells and n not in seen:
                seen.add(n)
                stack.append(n)
    return seen == cells
