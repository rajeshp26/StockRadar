"""BE-09 regression: projection checkpoint must not default to a source-tree file.

Deployed environments require the DB checkpoint table; the file fallback is an
explicit opt-in and writes only outside the repository.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import services.event_projection_handler as eph


@pytest.fixture
def fake_constructors():
    with (
        patch.object(eph, "EventStore", MagicMock()),
        patch.object(eph, "ReplayEngine", MagicMock()),
    ):
        yield


def test_default_checkpoint_path_is_outside_backend_source_tree():
    backend_root = Path(eph.__file__).resolve().parent.parent
    path = Path(eph.CHECKPOINT_FILE).resolve()

    assert path != backend_root
    assert backend_root not in path.parents


def test_configured_source_tree_path_is_rejected():
    backend_root = Path(eph.__file__).resolve().parent.parent
    bad_path = backend_root / "data" / "projection_checkpoint.json"
    settings = SimpleNamespace(
        PROJECTION_CHECKPOINT_FILE=str(bad_path),
        PROJECTION_ALLOW_FILE_CHECKPOINT=True,
    )

    with patch.object(eph, "settings", settings):
        with pytest.raises(ValueError, match="outside the backend source tree"):
            eph._default_checkpoint_path()


def test_production_without_db_checkpoint_fails_fast(fake_constructors):
    settings = SimpleNamespace(
        ENVIRONMENT="production",
        PROJECTION_ALLOW_FILE_CHECKPOINT=False,
        PROJECTION_CHECKPOINT_FILE=None,
    )

    with (
        patch.object(eph, "settings", settings),
        patch.object(eph.EventProjectionHandler, "_check_event_sequence_table", return_value=False),
    ):
        with pytest.raises(RuntimeError, match="BE-09"):
            eph.EventProjectionHandler()


def test_staging_without_db_checkpoint_fails_fast(fake_constructors):
    settings = SimpleNamespace(
        ENVIRONMENT="staging",
        PROJECTION_ALLOW_FILE_CHECKPOINT=False,
        PROJECTION_CHECKPOINT_FILE=None,
    )

    with (
        patch.object(eph, "settings", settings),
        patch.object(eph.EventProjectionHandler, "_check_event_sequence_table", return_value=False),
    ):
        with pytest.raises(RuntimeError, match="BE-09"):
            eph.EventProjectionHandler()


def test_dev_file_fallback_loads_and_saves_outside_repo(fake_constructors, tmp_path):
    checkpoint = tmp_path / "nested" / "projection_checkpoint.json"
    settings = SimpleNamespace(
        ENVIRONMENT="development",
        PROJECTION_ALLOW_FILE_CHECKPOINT=True,
        PROJECTION_CHECKPOINT_FILE=str(checkpoint),
    )

    with (
        patch.object(eph, "settings", settings),
        patch.object(eph, "CHECKPOINT_FILE", checkpoint),
        patch.object(eph.EventProjectionHandler, "_check_event_sequence_table", return_value=False),
    ):
        handler = eph.EventProjectionHandler()
        assert handler._last_seq_id == 0  # no file yet

        handler._save_checkpoint(17)
        stored = json.loads(checkpoint.read_text())
        assert stored["last_seq_id"] == 17

    with (
        patch.object(eph, "settings", settings),
        patch.object(eph, "CHECKPOINT_FILE", checkpoint),
        patch.object(eph.EventProjectionHandler, "_check_event_sequence_table", return_value=False),
    ):
        reloaded = eph.EventProjectionHandler()

    assert reloaded._last_seq_id == 17


def test_file_fallback_disabled_does_not_write(fake_constructors, tmp_path):
    checkpoint = tmp_path / "should_not_exist.json"
    settings = SimpleNamespace(
        ENVIRONMENT="development",
        PROJECTION_ALLOW_FILE_CHECKPOINT=False,
        PROJECTION_CHECKPOINT_FILE=str(checkpoint),
    )

    with (
        patch.object(eph, "settings", settings),
        patch.object(eph, "CHECKPOINT_FILE", checkpoint),
        patch.object(eph.EventProjectionHandler, "_check_event_sequence_table", return_value=False),
    ):
        handler = eph.EventProjectionHandler()
        handler._save_checkpoint(42)

    assert not checkpoint.exists()


def test_db_checkpoint_is_used_when_table_available(fake_constructors):
    settings = SimpleNamespace(
        ENVIRONMENT="production",
        PROJECTION_ALLOW_FILE_CHECKPOINT=False,
        PROJECTION_CHECKPOINT_FILE=None,
    )
    table = MagicMock()
    table.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = (
        SimpleNamespace(data=[{"last_seq_id": 33}])
    )

    with (
        patch.object(eph, "settings", settings),
        patch.object(eph, "supabase", table),
        patch.object(eph.EventProjectionHandler, "_check_event_sequence_table", return_value=True),
    ):
        handler = eph.EventProjectionHandler()

    assert handler._last_seq_id == 33
