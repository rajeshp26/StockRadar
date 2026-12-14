"""Regression tests for the benchmark price-path bugs.

Two defects made the SPY benchmark a flat line equal to the portfolio's
initial value:

* ``_fetch_benchmark_price_rows`` read ``price_history`` without paging, so
  PostgREST returned only the OLDEST 1000 rows (SPY has 2,563) and every
  snapshot after 2020-09-22 reused a years-old mark.
* the materialised store merged builds produced from different grids, so one
  account key could hold a 2021-inception and a 2025-inception series at once.

These tests pin the paged read, the guards that refuse an unusable price path,
and the replace (never merge) write.
"""
from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

from application.services.portfolio_service import PortfolioService
from infrastructure.repositories.benchmark_series_repository import (
    BenchmarkSeriesRepository,
)

SNAPSHOTS = ["2026-01-02", "2026-06-02", "2026-12-31"]


@pytest.fixture
def service() -> PortfolioService:
    return PortfolioService(
        portfolio_repo=MagicMock(),
        financial_repo=MagicMock(),
        stock_provider=MagicMock(),
        defeat_beta_provider=MagicMock(),
    )


class _CappedPriceTable:
    """Fake PostgREST table that enforces the 1000-row page cap."""

    POSTGREST_CAP = 1000

    def __init__(self, total: int):
        self.total = total
        self.ranges: list[tuple[int, int]] = []
        self._offset = 0
        self._limit = None

    def select(self, *args, **kwargs):
        return self

    def eq(self, *args, **kwargs):
        return self

    def gte(self, *args, **kwargs):
        return self

    def lte(self, *args, **kwargs):
        return self

    def order(self, *args, **kwargs):
        return self

    def range(self, start, end):
        self._offset = start
        self._limit = end - start + 1
        self.ranges.append((start, end))
        return self

    def execute(self):
        start = self._offset
        limit = min(self._limit or self.POSTGREST_CAP, self.POSTGREST_CAP)
        last = min(start + limit, self.total)
        rows = [
            {
                "price_date": (date(2016, 10, 3) + timedelta(days=i)).isoformat(),
                "adj_close": 200.0 + i * 0.01,
                "close_price": 200.0 + i * 0.01,
            }
            for i in range(start, last)
        ]
        return MagicMock(data=rows)


def test_paged_fetch_reads_past_the_postgrest_cap(service, monkeypatch):
    """SPY has 2,563 rows; an unpaged read silently stopped at 1,000."""
    table = _CappedPriceTable(total=2563)
    fake = MagicMock()
    fake.table.return_value = table
    monkeypatch.setattr("application.services.portfolio_service.supabase", fake)

    rows = service._fetch_benchmark_price_rows(
        61, date(2016, 10, 1), date(2026, 12, 13)
    )

    assert len(rows) == 2563
    dates = [row["price_date"] for row in rows]
    assert dates == sorted(dates)
    # Three pages: 1000 + 1000 + 563.
    assert len(table.ranges) == 3


def test_failed_page_returns_no_rows_rather_than_a_truncated_path(
    service, monkeypatch
):
    """A partial price path is the same bug; refuse it instead of serving it."""
    table = _CappedPriceTable(total=2563)

    calls = {"n": 0}
    original = table.execute

    def flaky():
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("connection reset mid-pagination")
        return original()

    table.execute = flaky
    fake = MagicMock()
    fake.table.return_value = table
    monkeypatch.setattr("application.services.portfolio_service.supabase", fake)

    assert service._fetch_benchmark_price_rows(
        61, date(2016, 10, 1), date(2026, 12, 13)
    ) == []


def test_sparse_detection_requires_two_distinct_prices(service: PortfolioService):
    assert service._benchmark_rows_are_sparse([])
    assert service._benchmark_rows_are_sparse(
        [{"adj_close": 779.68, "close_price": 779.68}]
    )
    assert service._benchmark_rows_are_sparse(
        [
            {"adj_close": 779.68, "close_price": 779.68},
            {"adj_close": 779.68, "close_price": 779.68},
        ]
    )
    assert not service._benchmark_rows_are_sparse(
        [
            {"adj_close": 680.73, "close_price": 680.73},
            {"adj_close": 705.29, "close_price": 705.29},
        ]
    )


def test_stale_price_path_is_refused(service: PortfolioService):
    """The observed defect: SPY history ended 2020-09-22, snapshots ran to 2026.

    ``_nearest_price`` reused the 2020 mark for every snapshot, so the benchmark
    value equalled the portfolio's initial value on every date.
    """
    rows = [
        {"price_date": "2020-09-21", "adj_close": 328.0, "close_price": 328.0},
        {"price_date": "2020-09-22", "adj_close": 330.3, "close_price": 330.3},
    ]
    result = service._simulate_benchmark_value(
        benchmark_company_id=61,
        start_date=date(2021, 1, 7),
        end_date=date(2026, 12, 13),
        initial_value=779.68,
        cashflow_deltas=[],
        snapshot_dates=SNAPSHOTS,
        price_rows=rows,
    )
    assert result is None


def test_flat_series_is_refused_when_prices_do_span_the_window(
    service: PortfolioService,
):
    """Three identical marks across the window cannot be a real market path."""
    rows = [
        {"price_date": "2026-01-02", "adj_close": 779.68, "close_price": 779.68},
        {"price_date": "2026-06-02", "adj_close": 779.68, "close_price": 779.68},
        {"price_date": "2026-12-31", "adj_close": 779.68, "close_price": 779.68},
    ]
    result = service._simulate_benchmark_value(
        benchmark_company_id=61,
        start_date=date(2026, 1, 2),
        end_date=date(2026, 12, 31),
        initial_value=779.68,
        cashflow_deltas=[],
        snapshot_dates=SNAPSHOTS,
        price_rows=rows,
    )
    assert result is None


def test_short_flat_window_is_not_mistaken_for_a_bug(service: PortfolioService):
    """Two points can legitimately be equal; only 3+ identical marks are stale."""
    rows = [
        {"price_date": "2026-12-10", "adj_close": 700.0, "close_price": 700.0},
    ]
    result = service._simulate_benchmark_value(
        benchmark_company_id=61,
        start_date=date(2026, 12, 10),
        end_date=date(2026, 12, 13),
        initial_value=779.68,
        cashflow_deltas=[],
        snapshot_dates=["2026-12-11", "2026-12-12"],
        price_rows=rows,
    )
    assert result is not None
    assert len(result) == 2


def test_varied_benchmark_series_is_kept(service: PortfolioService):
    rows = [
        {"price_date": "2026-01-02", "adj_close": 100.0, "close_price": 100.0},
        {"price_date": "2026-06-02", "adj_close": 110.0, "close_price": 110.0},
        {"price_date": "2026-12-31", "adj_close": 120.0, "close_price": 120.0},
    ]
    result = service._simulate_benchmark_value(
        benchmark_company_id=61,
        start_date=date(2026, 1, 2),
        end_date=date(2026, 12, 31),
        initial_value=10000.0,
        cashflow_deltas=[],
        snapshot_dates=SNAPSHOTS,
        price_rows=rows,
    )
    assert result is not None
    assert len({round(point["value"], 2) for point in result}) > 1


# ── Replace, never merge ─────────────────────────────────────────────────────

def _repo_with_recorder():
    order: list[str] = []
    client = MagicMock()
    table = client.table.return_value

    delete = table.delete.return_value
    delete.eq.return_value = delete

    def _delete():
        order.append("delete")
        return MagicMock(data=[])

    delete.execute.side_effect = _delete

    upsert = table.upsert
    upsert_exec = upsert.return_value

    def _upsert():
        order.append("upsert")
        return MagicMock(data=[{"ok": True}])

    upsert_exec.execute.side_effect = _upsert
    return BenchmarkSeriesRepository(client=client), client, delete, upsert, order


def test_replace_series_drops_the_previous_build_before_writing():
    repo, _client, delete, upsert, order = _repo_with_recorder()

    written = repo.replace_series(
        "25,26,27,28,29",
        "SPY",
        points=[{"date": "2026-12-13", "value": 800.0}],
        inception_date=date(2021, 1, 7),
        initial_value=779.68,
        fingerprint="fp",
        last_mark_date=date(2026, 12, 13),
    )

    assert written == 1
    assert order == ["delete", "upsert"]
    delete.eq.assert_any_call("account_key", "25,26,27,28,29")
    delete.eq.assert_any_call("symbol", "SPY")
    upsert.assert_called_once()


def test_replace_series_keeps_the_old_series_when_the_delete_fails():
    repo, _client, delete, upsert, _order = _repo_with_recorder()
    delete.execute.side_effect = RuntimeError("delete denied")

    written = repo.replace_series(
        "25,26",
        "SPY",
        points=[{"date": "2026-12-13", "value": 800.0}],
        inception_date=date(2021, 1, 7),
        initial_value=779.68,
        fingerprint="fp",
        last_mark_date=date(2026, 12, 13),
    )

    assert written == 0
    upsert.assert_not_called()
