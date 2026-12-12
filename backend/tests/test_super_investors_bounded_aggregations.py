"""BE-11 regression: public super-investor aggregations are throttled, bounded and cached."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from starlette.requests import Request

import api.super_investors as si
from application.services.super_investors_cache import invalidate_super_investors_cache


class _RecordingQuery:
    def __init__(self, rows, log):
        self._rows = rows
        self._log = log

    def select(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def gte(self, *a, **k):
        return self

    def in_(self, *a, **k):
        return self

    def order(self, *a, **k):
        return self

    def ilike(self, *a, **k):
        return self

    def limit(self, n, *a, **k):
        self._log.append(n)
        return self

    def execute(self):
        return SimpleNamespace(data=self._rows, count=len(self._rows))


class _RecordingClient:
    def __init__(self, tables):
        self._tables = tables
        self.limits: list[int] = []
        self.table_calls: list[str] = []

    def table(self, name):
        self.table_calls.append(name)
        return _RecordingQuery(self._tables.get(name, []), self.limits)


def _request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 1234),
            "server": ("testserver", 80),
            "scheme": "http",
        }
    )


@pytest.fixture(autouse=True)
def _fresh_cache():
    invalidate_super_investors_cache()
    yield
    invalidate_super_investors_cache()


@pytest.mark.parametrize(
    "endpoint",
    [
        "get_overview",
        "get_top_stocks",
        "get_overlap",
        "get_activity",
        "get_investors_list",
        "get_investor_portfolio",
        "get_sector_breakdown",
    ],
)
def test_public_aggregation_is_rate_limited(endpoint):
    # slowapi's @limiter.limit wraps the endpoint via functools.wraps.
    assert hasattr(getattr(si, endpoint), "__wrapped__")


def test_per_ticker_read_is_not_double_wrapped():
    assert not hasattr(si.get_super_investors, "__wrapped__")


def test_aggregation_cache_keys_are_stable_and_distinct():
    assert si._agg_cache_key("overview") == si._agg_cache_key("overview")
    assert si._agg_cache_key("top-stocks", sector="Tech", limit=50) == (
        si._agg_cache_key("top-stocks", limit=50, sector="Tech")
    )
    assert si._agg_cache_key("top-stocks", sector="Tech") != (
        si._agg_cache_key("top-stocks", sector="Energy")
    )


async def test_overview_bounds_rows_and_serves_repeat_from_cache():
    client = _RecordingClient(
        {
            "institutional_holdings": [
                {
                    "company_id": 1,
                    "investor_id": 1,
                    "change_type": "new",
                    "quarter_end_date": "2026-06-30",
                }
            ],
            "institutional_investors": [],
            "companies": [
                {
                    "company_id": 1,
                    "ticker_symbol": "AAPL",
                    "company_name": "Apple Inc",
                    "sector": "Technology",
                }
            ],
        }
    )
    with patch("api.super_investors.supabase", client):
        first = await si.get_overview.__wrapped__(_request())
        second = await si.get_overview.__wrapped__(_request())

    assert first == second
    # Latest-quarter lookup uses limit(1); the two aggregation reads use the cap.
    assert client.limits == [1, si._AGG_MAX_ROWS, si._AGG_MAX_ROWS]
    # The second call was served from cache: no further table reads.
    assert client.table_calls.count("institutional_holdings") == 3
