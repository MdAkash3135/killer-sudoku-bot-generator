"""killer_engine must stay a plain Python package, and the Django side may only
use its public API (generate / verify / LEVELS) — no puzzle logic in Django."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PUBLIC_API = {"generate", "verify", "LEVELS"}


def imports(path: Path):
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, None
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                yield node.module or "", alias.name


@pytest.mark.parametrize("path", sorted((ROOT / "killer_engine").glob("*.py")), ids=lambda p: p.name)
def test_engine_has_no_django_imports(path):
    for module, _ in imports(path):
        assert not module.startswith(("django", "celery", "channels", "books", "config")), module


@pytest.mark.parametrize(
    "path",
    sorted(p for p in (ROOT / "books").rglob("*.py") if "migrations" not in p.parts),
    ids=lambda p: str(p.relative_to(ROOT)),
)
def test_django_uses_only_the_public_engine_api(path):
    for module, name in imports(path):
        if module == "killer_engine":
            assert name in PUBLIC_API, f"{path.name} imports killer_engine.{name}"
        assert not module.startswith("killer_engine."), f"{path.name} reaches into {module}"
