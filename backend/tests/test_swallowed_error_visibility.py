"""BE-15 regression: swallowed failures must be logged and surfaced.

The sentinel strings are synthetic test values, never real credentials.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from starlette.requests import Request

import api.portfolio as portfolio
import api.watchlists as watchlists
from infrastructure.repositories.portfolio_repository import _batch_execute

PRICE_SENTINEL = "SENTINEL_BE15_PRICE_FETCH"
CDR_SENTINEL = "SENTINEL_BE15_CDR_LOOKUP"
BATCH_SENTINEL = "SENTINEL_BE15_BATCH_QUERIES"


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


class _Query:
    def __init__(self, data):
        self._data = data

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, *_args, **_kwargs):
        return self

    def in_(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def execute(self):
        if isinstance(self._data, Exception):
            raise self._data
        return SimpleNamespace(data=self._data)


def test_batch_execute_records_ids_that_still_fail(caplog):
    failed_ids: list[int] = []

    def batch_fn(_chunk):
        raise RuntimeError(BATCH_SENTINEL)

    def single_fn(aid):
        if aid == 2:
            raise RuntimeError(BATCH_SENTINEL)
        return [{"account_id": aid}]

    with caplog.at_level(logging.ERROR):
        result = _batch_execute(
            [1, 2], batch_fn, single_fn, batch_size=2,
            partial_failed_ids=failed_ids,
        )

    assert [row["account_id"] for row in result] == [1]
    assert failed_ids == [2]
    assert BATCH_SENTINEL in caplog.text


def test_legacy_quote_marks_failed_cdr_check(monkeypatch, caplog):
    def table(name):
        if name == "companies":
            return _Query([{"company_id": 7, "currency": "USD", "cdr_ratio": 12.0}])
        if name == "portfolio_holdings":
            return _Query(RuntimeError(CDR_SENTINEL))
        if name == "current_market_data":
            return _Query([{"current_price": 350.0, "close_price": 345.0,
                            "last_updated": "2026-01-01T00:00:00Z"}])
        raise AssertionError(f"unexpected table {name}")

    monkeypatch.setattr(watchlists.supabase, "table", table)

    with caplog.at_level(logging.WARNING):
        result = watchlists.get_stock_quote("AAPL", None, {"sub": "auth-1"})

    assert result["isStale"] is True
    assert result["source"] == "cdr_check_failed"
    assert CDR_SENTINEL not in str(result)
    assert CDR_SENTINEL in caplog.text


def test_legacy_quote_logs_non_numeric_change_inputs(monkeypatch, caplog):
    def table(name):
        if name == "companies":
            return _Query([{"company_id": 7, "currency": "USD", "cdr_ratio": None}])
        if name == "portfolio_holdings":
            return _Query([])
        if name == "current_market_data":
            return _Query([{"current_price": "not-a-number", "close_price": 345.0,
                            "last_updated": "2026-01-01T00:00:00Z"}])
        raise AssertionError(f"unexpected table {name}")

    monkeypatch.setattr(watchlists.supabase, "table", table)

    with caplog.at_level(logging.WARNING):
        result = watchlists.get_stock_quote("AAPL", None, {"sub": "auth-1"})

    assert result["change"] is None
    assert result["changePercent"] is None
    assert "Non-numeric current_price" in caplog.text


class _FakeDashboardRepo:
    def __init__(self, partial_failed_ids=None):
        self.partial_failed_ids = partial_failed_ids
        self.accounts = [{
            "account_id": 1,
            "account_name": "TFSA",
            "account_type": "TFSA",
            "currency": "CAD",
            "portfolio_brokerages": {},
        }]
        self.holdings = [{
            "holding_id": 1,
            "account_id": 1,
            "symbol": "AAPL",
            "company_name": "Apple",
            "company_id": 11,
            "quantity": 2,
            "average_cost": 100.0,
            "total_cost": 200.0,
            "realized_gain_loss": 0.0,
        }]

    def get_user_all_holdings(self, _db_user_id):
        return [dict(h) for h in self.holdings]

    def get_user_accounts(self, _db_user_id, active_only=True):
        return [dict(a) for a in self.accounts]

    def get_accounts_dividends_by_year(
        self, _account_ids, _year, partial_failed_ids=None
    ):
        if partial_failed_ids is not None and self.partial_failed_ids:
            partial_failed_ids.extend(self.partial_failed_ids)
        return []


@pytest.mark.asyncio
async def test_dashboard_flags_price_fetch_failure(monkeypatch, caplog):
    monkeypatch.setattr(portfolio, "PortfolioRepository", _FakeDashboardRepo)
    monkeypatch.setattr(portfolio, "_get_company_cdr_ratios", lambda _cids: {})
    monkeypatch.setattr(portfolio.settings, "ENABLE_FX_CONVERSION", False)
    monkeypatch.setattr(
        portfolio.supabase,
        "table",
        lambda _name: (_ for _ in ()).throw(RuntimeError(PRICE_SENTINEL)),
    )

    with caplog.at_level(logging.ERROR):
        result = await portfolio._get_dashboard_from_prices(1)

    assert result["data_quality_flag"] == "COST_FALLBACK"
    assert PRICE_SENTINEL in caplog.text


@pytest.mark.asyncio
async def test_dashboard_flags_partial_dividend_failure(monkeypatch):
    class PartialRepo(_FakeDashboardRepo):
        def __init__(self):
            super().__init__(partial_failed_ids=[1])

        def get_user_all_holdings(self, _db_user_id):
            return []

    monkeypatch.setattr(portfolio, "PortfolioRepository", PartialRepo)

    result = await portfolio._get_dashboard_from_prices(1)

    assert result["data_quality_flag"] == "INCOMPLETE"


@pytest.mark.asyncio
async def test_account_holdings_flags_price_fetch_failure(monkeypatch, caplog):
    holding = {
        "holding_id": 1,
        "symbol": "AAPL",
        "company_name": "Apple",
        "company_id": 11,
        "sector": "Technology",
        "industry": "Hardware",
        "quantity": 2.0,
        "average_cost": 100.0,
        "total_cost": 200.0,
        "realized_gain_loss": 0.0,
        "first_purchase_date": None,
        "last_transaction_date": None,
        "account_name": "TFSA",
        "account_type": "TFSA",
    }

    class HoldingsRepo:
        def get_account_by_id(self, account_id):
            return {
                "account_id": account_id,
                "user_id": 1,
                "account_name": "TFSA",
                "currency": "CAD",
            }

        def get_account_holdings(self, _account_id):
            return [dict(holding)]

    monkeypatch.setattr(portfolio, "_resolve_db_user_id", lambda _auth_id: 1)
    monkeypatch.setattr(portfolio, "PortfolioRepository", HoldingsRepo)
    monkeypatch.setattr(portfolio, "_get_company_cdr_ratios", lambda _cids: {})
    monkeypatch.setattr(portfolio.settings, "ENABLE_FX_CONVERSION", False)
    monkeypatch.setattr(
        portfolio.supabase,
        "table",
        lambda _name: (_ for _ in ()).throw(RuntimeError(PRICE_SENTINEL)),
    )

    with caplog.at_level(logging.ERROR):
        response = await portfolio.get_account_holdings(
            _request(), 1, {"sub": "auth-1"}
        )

    assert response.data_quality_flag == "INCOMPLETE"
    assert response.holdings[0].data_quality_flag == "COST_FALLBACK"
    assert PRICE_SENTINEL in caplog.text
