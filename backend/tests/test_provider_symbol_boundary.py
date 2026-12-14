"""Regression tests for the stored-symbol -> provider-symbol boundary.

Origin: `stored_symbol` deliberately hyphenates the venue (``ENB.TO`` ->
``ENB-TO``, fingerprint-stable) and the inverse `_provider_lookup_symbol`
existed and was tested, but the price scheduler never called it. It passed the
stored ticker straight to yfinance, which appended a suffix again
(``ENB-TO`` + ``TOR`` -> ``ENB-TO.TO``). Verified in production: 39 of 42
broker-notation holdings had no price.
"""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from domain.listing_identity import provider_lookup_symbol


@pytest.mark.parametrize("stored,exchange,expected", [
    ("ENB-TO", None, "ENB.TO"),
    ("ENB-TO", "TOR", "ENB.TO"),
    ("ENB.TO", "TOR", "ENB.TO"),      # never doubled
    ("AQN-TO", "TOR", "AQN.TO"),
    ("AQN", "TOR", "AQN.TO"),
    ("AQN", "XTSE", "AQN.TO"),        # MIC alias
    ("YTSL-NE", None, "YTSL.NE"),
    ("YTSL", "NEO", "YTSL.NE"),
    ("BEP-UN", None, "BEP-UN"),       # unit suffix is not a venue
    ("BEP-UN", "TOR", "BEP-UN.TO"),
    ("AAPL", None, "AAPL"),
    ("AAPL.NE", None, "AAPL.NE"),
    ("AAPL", "NMS", "AAPL"),
])
def test_provider_lookup_symbol(stored, exchange, expected):
    assert provider_lookup_symbol(stored, exchange) == expected


class _Resp:
    def __init__(self, data):
        self.data = data


class FakeClient:
    """Minimal PostgREST fake for PriceRepository."""

    def __init__(self, tables):
        self._tables = tables

    def table(self, name):
        return _Query(self._tables.get(name, []))


class _Query:
    def __init__(self, data):
        self._data = data
        self._filters = {}

    def select(self, *a, **k):
        return self

    def in_(self, key, values):
        self._filters[key] = set(values)
        return self

    def eq(self, key, value):
        self._filters[key] = {value}
        return self

    def execute(self):
        rows = self._data
        for key, allowed in self._filters.items():
            rows = [r for r in rows if r.get(key) in allowed]
        return _Resp(rows)


def test_active_symbols_prefer_the_security_master():
    from infrastructure.repositories.price_repository import PriceRepository

    client = FakeClient({
        "portfolio_holdings": [
            {"company_id": 69, "security_id": 3124, "symbol": "AAPL", "exchange_override": "TOR"},
            {"company_id": 3223, "security_id": None, "symbol": "ENB-TO", "exchange_override": None},
        ],
        "watchlist_items": [],
        "securities": [
            {"security_id": 3124, "provider_symbol": "AAPL.NE", "symbol": "AAPL"},
        ],
    })
    repo = PriceRepository(client=client)
    by_cid = {s["company_id"]: s for s in repo.get_all_active_symbols()}

    assert by_cid[69]["provider_symbol"] == "AAPL.NE"   # security master wins
    assert by_cid[3223]["provider_symbol"] == "ENB.TO"  # derived from the stored form


def test_two_company_rows_sharing_one_listing_both_receive_the_price():
    """A legacy ticker and the broker's hyphenated one can name one listing."""
    import application.jobs.price_ingestion_job as job

    fake_repo = MagicMock()
    fake_repo.get_all_active_symbols.return_value = [
        {"company_id": 123, "symbol": "ENB", "exchange_override": "TOR",
         "provider_symbol": "ENB.TO"},
        {"company_id": 3166, "symbol": "ENB-TO", "exchange_override": "TOR",
         "provider_symbol": "ENB.TO"},
    ]
    fake_provider = MagicMock()
    fake_provider.get_stock_details.return_value = MagicMock(price=67.21)

    with patch.object(job, "repo", fake_repo), \
         patch.object(job, "stock_provider", fake_provider), \
         patch.object(job, "_update_cdr_ratios", AsyncMock()), \
         patch.object(job, "_emit_split_events", MagicMock()):
        asyncio.run(job.refresh_all_prices())

    written = {c.kwargs["company_id"] for c in fake_repo.upsert_price_source.call_args_list}
    assert written == {123, 3166}, "a dict keyed by symbol silently dropped one holder"


def test_refresh_uses_the_provider_symbol_and_no_secondary_suffix():
    import application.jobs.price_ingestion_job as job

    fake_repo = MagicMock()
    fake_repo.get_all_active_symbols.return_value = [
        {"company_id": 3223, "symbol": "ENB-TO", "exchange_override": "TOR",
         "provider_symbol": "ENB.TO"},
    ]

    seen = {}

    def fake_details(symbol, exchange=None):
        seen["symbol"] = symbol
        seen["exchange"] = exchange
        return MagicMock(price=51.25)

    fake_provider = MagicMock()
    fake_provider.get_stock_details.side_effect = fake_details

    with patch.object(job, "repo", fake_repo), \
         patch.object(job, "stock_provider", fake_provider), \
         patch.object(job, "_update_cdr_ratios", AsyncMock()), \
         patch.object(job, "_emit_split_events", MagicMock()):
        asyncio.run(job.refresh_all_prices())

    assert seen["symbol"] == "ENB.TO"
    assert seen["exchange"] is None, "a qualified symbol must not be suffix-resolved again"
    fake_repo.upsert_price_source.assert_called_once()
    assert fake_repo.upsert_price_source.call_args.kwargs["company_id"] == 3223
