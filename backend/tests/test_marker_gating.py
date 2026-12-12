"""X-07: the live-stack marker documented in pyproject.toml must be executable."""

import importlib.util
from pathlib import Path

import pytest

_CONFTEST = Path(__file__).resolve().parent / "conftest.py"
_spec = importlib.util.spec_from_file_location("stockerpro_backend_conftest", _CONFTEST)
_conftest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_conftest)


class _Marker:
    def __init__(self, name: str):
        self.name = name


class _Item:
    def __init__(self, *markers: str):
        self._markers = [_Marker(name) for name in markers]
        self.added = []

    def iter_markers(self):
        return iter(self._markers)

    def add_marker(self, marker):
        self.added.append(marker)


@pytest.mark.parametrize("marker", ["integration", "e2e", "browser"])
def test_live_markers_skip_by_default(monkeypatch, marker):
    monkeypatch.delenv("RUN_INTEGRATION_TESTS", raising=False)
    item = _Item(marker)

    _conftest.pytest_collection_modifyitems(None, [item])

    assert [getattr(m, "name", None) for m in item.added] == ["skip"]


@pytest.mark.parametrize("marker", ["integration", "e2e", "browser"])
def test_live_markers_run_when_explicitly_opted_in(monkeypatch, marker):
    monkeypatch.setenv("RUN_INTEGRATION_TESTS", "1")
    item = _Item(marker)

    _conftest.pytest_collection_modifyitems(None, [item])

    assert item.added == []


def test_non_live_markers_are_untouched(monkeypatch):
    monkeypatch.delenv("RUN_INTEGRATION_TESTS", raising=False)
    item = _Item("data_integrity")

    _conftest.pytest_collection_modifyitems(None, [item])

    assert item.added == []
