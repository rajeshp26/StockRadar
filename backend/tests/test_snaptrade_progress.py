"""Live sync progress (design §6.5, §7.5 step H, §16.3).

The failure these tests guard against: a run reported ``status=running`` with
every counter at zero until it jumped to a terminal state, so the connections
surface could not say which account was importing or how far the transaction
pages had advanced.
"""
from __future__ import annotations

from types import SimpleNamespace

from services.snaptrade import sync as sync_module


class _RecordingQuery:
    def __init__(self, captured: dict, table_name: str):
        self._captured = captured
        self._captured.setdefault("tables", []).append(table_name)

    def update(self, payload):
        self._captured["payload"] = payload
        return self

    def eq(self, *args, **kwargs):
        self._captured.setdefault("filters", []).append((args, kwargs))
        return self

    def execute(self):
        return SimpleNamespace(data=[])


class _RecordingSupabase:
    def __init__(self):
        self.captured: dict = {}

    def table(self, name):
        return _RecordingQuery(self.captured, name)


class _PageClient:
    def __init__(self, pages):
        self._pages = list(pages)
        self.offsets: list[int] = []

    def transactions(self, account_id, *, offset, limit, start_date, end_date):
        self.offsets.append(offset)
        return self._pages.pop(0)


def test_fetch_activities_reports_cumulative_progress_each_page(monkeypatch):
    # Two pages of four rows: the poller must see (2/4) then (4/4), not a
    # single write at completion.
    monkeypatch.setattr(sync_module.time, "sleep", lambda _seconds: None)
    client = _PageClient(
        [
            {
                "data": [{"type": "ADJUSTMENT"}, {"type": "ADJUSTMENT"}],
                "pagination": {"total": 4},
            },
            {
                "data": [{"type": "ADJUSTMENT"}, {"type": "ADJUSTMENT"}],
                "pagination": {"total": 4},
            },
        ]
    )
    seen: list[tuple[int, int | None]] = []

    rows, next_offset, complete, fetched = sync_module._fetch_activities(
        client,  # type: ignore[arg-type]
        snaptrade_account_id="vendor-account",
        activity_account_id="snaptrade:number:ABC",
        window_start=None,
        window_end=None,
        start_offset=0,
        unsupported={},
        on_progress=lambda so_far, total: seen.append((so_far, total)),
    )

    assert complete is True
    assert next_offset == 4
    assert fetched == 4
    assert seen == [(2, 4), (4, 4)]
    # ADJUSTMENT is deliberately unsupported; the fetched count is the raw
    # vendor row count, which is what progress must report.
    assert rows == []
    assert client.offsets == [0, 2]


def test_claiming_pending_run_resets_the_clock_and_sets_starting_phase(monkeypatch):
    fake = _RecordingSupabase()
    monkeypatch.setattr(sync_module, "supabase", fake)

    run_id = sync_module._start_sync_run(
        broker_account_id=11,
        trigger="manual",
        window_start=None,
        window_end=None,
        offset=0,
        sync_run_id=77,
    )

    assert run_id == 77
    payload = fake.captured["payload"]
    assert payload["status"] == "running"
    assert payload["phase"] == "starting"
    # A pending row is created at enqueue time; the run clock starts at claim.
    assert payload["started_at"]
    assert payload["activities_total"] is None


def test_failed_run_keeps_incremental_counters_it_already_reported(monkeypatch):
    fake = _RecordingSupabase()
    monkeypatch.setattr(sync_module, "supabase", fake)

    sync_module._finish_sync_run(
        sync_run_id=88,
        status="failed",
        counters={
            "activities_fetched": 0,
            "positions_fetched": 3,
            "warnings": [],
            "unsupported_types": [],
        },
        error="vendor exploded mid-page",
    )

    payload = fake.captured["payload"]
    assert payload["status"] == "failed"
    assert payload["positions_fetched"] == 3
    # The in-memory defaults are zero/empty because the run never returned from
    # the page loop; writing them would erase the progress already persisted.
    assert "activities_fetched" not in payload
    assert "warnings" not in payload
    assert "phase" not in payload


def test_completed_run_writes_authoritative_counters_and_done_phase(monkeypatch):
    fake = _RecordingSupabase()
    monkeypatch.setattr(sync_module, "supabase", fake)

    sync_module._finish_sync_run(
        sync_run_id=89,
        status="completed",
        counters={
            "activities_fetched": 0,
            "positions_fetched": 0,
            "warnings": [],
        },
    )

    payload = fake.captured["payload"]
    assert payload["status"] == "completed"
    assert payload["phase"] == "done"
    assert payload["activities_fetched"] == 0
    assert payload["warnings"] == []


# --------------------------------------------------------------------------
# Typical run duration: the fallback the client uses when a rate cannot exist.
# An incremental vendor window is a single page, so `activities_total` equals
# `activities_fetched` and the remaining-time projection is correctly empty.
# --------------------------------------------------------------------------


def _run_row(status: str, started: str | None, completed: str | None) -> dict:
    return {"status": status, "started_at": started, "completed_at": completed}


def test_typical_duration_is_the_median_of_finished_runs_only() -> None:
    from api.snaptrade import _median_run_seconds

    # Newest first: 12s, 8s, failed(60s), 10s.
    rows = [
        _run_row("completed", "2026-12-12T00:00:00+00:00", "2026-12-12T00:00:12+00:00"),
        _run_row("partial", "2026-12-11T23:00:00+00:00", "2026-12-11T23:00:08+00:00"),
        _run_row("failed", "2026-12-11T22:00:00+00:00", "2026-12-11T22:01:00+00:00"),
        _run_row("completed", "2026-12-11T21:00:00+00:00", "2026-12-11T21:00:10+00:00"),
    ]

    # A failure's completed_at is when it gave up, not how long a sync takes.
    assert _median_run_seconds(rows) == 10


def test_typical_duration_is_absent_without_a_finished_run() -> None:
    from api.snaptrade import _median_run_seconds

    assert _median_run_seconds([]) is None
    assert (
        _median_run_seconds(
            [
                _run_row("running", "2026-12-12T00:00:00+00:00", None),
                _run_row("failed", "2026-12-11T22:00:00+00:00", "2026-12-11T22:01:00+00:00"),
                _run_row("completed", None, "2026-12-11T21:00:10+00:00"),
                # A completion before its start is corrupt, not a negative duration.
                _run_row("completed", "2026-12-11T21:00:10+00:00", "2026-12-11T21:00:00+00:00"),
            ]
        )
        is None
    )


def test_typical_duration_samples_only_the_newest_runs_and_never_undercuts_a_second() -> None:
    from api.snaptrade import TYPICAL_RUN_SAMPLE, _median_run_seconds

    # Five recent one-minute runs, then one ancient single-second run. If the
    # sample were unbounded the ancient row would drag the median to ~31s.
    rows = [
        _run_row("completed", "2026-12-12T00:00:00+00:00", "2026-12-12T00:01:00+00:00")
        for _ in range(TYPICAL_RUN_SAMPLE)
    ]
    rows.append(
        _run_row("completed", "2026-12-01T00:00:00+00:00", "2026-12-01T00:00:01+00:00")
    )

    assert _median_run_seconds(rows) == 60
    # A sub-second median still reports one second, never zero.
    assert (
        _median_run_seconds(
            [_run_row("completed", "2026-12-12T00:00:00+00:00", "2026-12-12T00:00:00.200000+00:00")]
        )
        == 1
    )

