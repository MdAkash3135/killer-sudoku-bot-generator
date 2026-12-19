"""Shared test setup for the Django side.

Engine tests (test_engine.py) need nothing from here. Django tests run against
PostgreSQL (pytest-django creates and drops a throw-away test database), with
an in-memory channel layer and a temporary MEDIA_ROOT so no Redis or files
are left behind.
"""

import pytest
from django.conf import settings as django_settings

# Persistent connections opened by Channels' worker threads would keep the
# test database busy and stop pytest-django from dropping it at the end.
django_settings.DATABASES["default"]["CONN_MAX_AGE"] = 0


@pytest.fixture(autouse=True)
def _isolated_settings(settings, tmp_path):
    settings.CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.STORAGES = {
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }


def assert_valid_puzzle(p: dict) -> None:
    """Independent structural checks: cover, connected cages, sums, no repeats, valid sudoku."""
    sol = p["solution"]
    cells = sorted(tuple(cell) for cage in p["cages"] for cell in cage["cells"])
    assert cells == [(r, c) for r in range(9) for c in range(9)], "every cell in exactly one cage"
    for cage in p["cages"]:
        digits = [sol[r][c] for r, c in cage["cells"]]
        assert len(set(digits)) == len(digits), "repeated digit in a cage"
        assert sum(digits) == cage["sum"], "cage sum does not match the solution"
        assert _connected(cage["cells"]), "cage cells must share sides"
    full = set(range(1, 10))
    for i in range(9):
        assert set(sol[i]) == full and {sol[r][i] for r in range(9)} == full
    for br in (0, 3, 6):
        for bc in (0, 3, 6):
            assert {sol[br + r][bc + c] for r in range(3) for c in range(3)} == full


def _connected(cells) -> bool:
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
