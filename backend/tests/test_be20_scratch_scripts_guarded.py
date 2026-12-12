"""BE-20 regression: one-off DB diagnostics are scratch-only and import-safe."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRATCH = BACKEND_ROOT / "scripts" / "scratch"

MOVED_NAMES = (
    "account_audit.py",
    "check_events_10_11_12.py",
    "db_gap_check.py",
    "db_gap_detail.py",
    "delete_bad_prices.py",
    "query_snapshots.py",
    "_tmp_check.py",
)

# The first two were gitignored already; they remain as import-safe pointers.
TRACKED_REMOVED = MOVED_NAMES[2:]


@pytest.mark.parametrize("name", TRACKED_REMOVED)
def test_tracked_root_script_removed(name):
    assert not (BACKEND_ROOT / name).exists(), f"{name} must not sit at the backend root"


@pytest.mark.parametrize("name", MOVED_NAMES[:2])
def test_ignored_root_script_is_import_safe_pointer(name):
    source = (BACKEND_ROOT / name).read_text(encoding="utf-8")
    assert 'if __name__ != "__main__":' in source
    assert "Import-time DB probes are disabled" in source
    assert "runpy.run_path" in source


@pytest.mark.parametrize("name", MOVED_NAMES)
def test_scratch_copy_is_guarded(name):
    source = (SCRATCH / name).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(SCRATCH / name))

    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Assign, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if (
            isinstance(node, ast.If)
            and "__name__" in ast.unparse(node.test)
            and "__main__" in ast.unparse(node.test)
        ):
            continue  # the guarded entry point is checked below
        if isinstance(node, ast.Expr):
            text = ast.unparse(node.value)
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                continue  # module docstring
            if text.startswith("sys.path.insert("):
                continue
            pytest.fail(f"unexpected import-time expression in {name}: {text}")
        pytest.fail(f"unexpected import-time statement in {name}: {type(node).__name__}")

    main_guards = [
        node
        for node in tree.body
        if isinstance(node, ast.If)
        and "__name__" in ast.unparse(node.test)
        and "__main__" in ast.unparse(node.test)
    ]
    assert main_guards, f"{name} has no __main__ guard"
    assert any(
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and getattr(stmt.value.func, "id", None) == "main"
        for stmt in main_guards[0].body
    ), f"{name} does not call main() from its guard"


def test_scratch_directory_is_ignored():
    gitignore = (BACKEND_ROOT.parent / ".gitignore").read_text(encoding="utf-8")
    assert "backend/scripts/scratch/" in gitignore
