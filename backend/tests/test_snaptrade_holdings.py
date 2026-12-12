"""Holdings merge and batch-reader rules (design §6.3, §8)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from services.snaptrade import holdings as holdings_module
from services.snaptrade.holdings import _latest_position_batch, build_holdings_rows


def _state(holdings):
    return SimpleNamespace(holdings=holdings)


def _holding(quantity, average_cost, total_cost, symbol, realized=0, day=date(2026, 10, 1)):
    return SimpleNamespace(
        quantity=Decimal(str(quantity)),
        average_cost=Decimal(str(average_cost)),
        total_cost=Decimal(str(total_cost)),
        realized_gain_loss=Decimal(str(realized)),
        symbol=symbol,
        trade_date=day,
    )


@pytest.fixture
def merged(monkeypatch):
    broker_rows = [
        {
            "symbol": "AAPL",
            "units": "5",
            "cost_basis": "175",
            "currency": "USD",
            "opening_date": "2026-11-10",
            "cash_equivalent": False,
            "skip_reason": None,
            "as_of": "2026-12-07T00:38:24Z",
        },
        {
            "symbol": "BTC",
            "units": "0.25",
            "cost_basis": "62000",
            "currency": "USD",
            "opening_date": "2026-11-08",
            "cash_equivalent": False,
            "skip_reason": "unsupported_instrument_kind:crypto",
            "as_of": "2026-12-07T00:38:24Z",
        },
    ]
    monkeypatch.setattr(
        holdings_module,
        "_latest_position_batch",
        lambda account_id, sync_run_id=None: ("2026-12-07T00:38:24Z", broker_rows),
    )
    monkeypatch.setattr(
        holdings_module,
        "_company_ids_for",
        lambda symbols: {"AAPL": 1, "BTC": 2, "MSFT": 3},
    )
    monkeypatch.setattr(holdings_module, "_account_currency", lambda account_id: "USD")

    state = _state(
        {
            1: _holding(99, 1, 99, "AAPL", realized=7, day=date(2026, 11, 1)),
            2: _holding(0.25, 62000, 15500, "BTC", day=date(2026, 11, 8)),
            3: _holding(10, 100, 1000, "MSFT", realized=2, day=date(2026, 10, 1)),
        }
    )
    return build_holdings_rows(18, state, {}, sync_run_id=12)


def test_broker_is_authority_for_quantity_cost_and_currency(merged):
    aapl = next(row for row in merged if row["symbol"] == "AAPL")

    assert aapl["quantity"] == 5.0
    assert aapl["average_cost"] == 175.0
    assert aapl["total_cost"] == 875.0
    assert aapl["currency"] == "USD"
    assert aapl["first_purchase_date"] == "2026-11-10"
    assert aapl["last_transaction_date"] == "2026-12-07"
    # Replay still owns realized gain/loss: the broker has no equivalent.
    assert aapl["realized_gain_loss"] == 7.0


def test_symbol_the_broker_marks_as_not_a_holding_is_excluded_from_replay(merged):
    # BTC exists in replay (the crypto BUY created a lot) but the broker's
    # position batch says it cannot be a holding. Excluding the row is not
    # enough: the symbol itself must be excluded.
    assert "BTC" not in {row["symbol"] for row in merged}


def test_replay_only_holding_uses_the_account_currency_not_a_hardcoded_cad(merged):
    msft = next(row for row in merged if row["symbol"] == "MSFT")

    assert msft["quantity"] == 10.0
    assert msft["currency"] == "USD"


# --------------------------------------------------------- batch reader rule


class _Query:
    def __init__(self, calls, results):
        self._calls = calls
        self._results = results

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self._calls.append((name, args, kwargs))
            return self

        return record

    def execute(self):
        return SimpleNamespace(data=self._results.pop(0))


class _Supabase:
    def __init__(self, results):
        self.calls = []
        self._results = list(results)

    def table(self, name):
        self.calls.append(("table", (name,), {}))
        return _Query(self.calls, self._results)


def test_unscoped_reader_only_reads_a_finished_batch(monkeypatch):
    fake = _Supabase(
        [
            [{"broker_account_id": 5}],
            [{"sync_run_id": 12, "completed_at": "2026-12-07T00:00:00Z", "started_at": None}],
            [{"symbol": "AAPL", "units": "5", "skip_reason": None}],
        ]
    )
    monkeypatch.setattr(holdings_module, "supabase", fake)

    as_of, rows = _latest_position_batch(18)

    assert as_of == "2026-12-07T00:00:00Z"
    assert rows[0]["symbol"] == "AAPL"
    assert ("in_", ("status", ["completed", "partial"]), {}) in fake.calls
    assert ("order", ("started_at",), {"desc": True}) in fake.calls


def test_sync_run_that_just_wrote_the_batch_reads_its_own_run(monkeypatch):
    # The run is still ``running`` during the rebuild, so naming it is the only
    # way the first sync can see its own positions.
    fake = _Supabase(
        [
            [{"broker_account_id": 5}],
            [{"sync_run_id": 12, "completed_at": None, "started_at": "2026-12-07T00:00:00Z"}],
            [{"symbol": "AAPL", "units": "5", "skip_reason": None}],
        ]
    )
    monkeypatch.setattr(holdings_module, "supabase", fake)

    as_of, _ = _latest_position_batch(18, sync_run_id=12)

    assert as_of == "2026-12-07T00:00:00Z"
    status_filters = [call for call in fake.calls if call[0] == "in_"]
    assert status_filters == []
