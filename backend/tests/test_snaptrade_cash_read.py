"""Cash read path: one broker-cash definition, both snapshot branches (R-3).

The overview endpoint reads cash through ``PortfolioRepository.get_cash_balance``.
The replay snapshot branch reads ``state.cash_balance``. Design §9.2 / R-3 says
the second must consult the same broker helper, or the two totals disagree the
moment ``ENABLE_EVENT_REPLAY_SNAPSHOTS`` is flipped.

These tests pin the seam, not the SQL: the SQL rules live in the POC and the
live end-to-end run.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from infrastructure.repositories.portfolio_repository import PortfolioRepository
from shared import replay_engine
from shared.replay_engine import AccountState, ReplayEngine

TODAY = date(2026, 12, 8)
BROKER_CASH = Decimal("500.00")


def _engine(monkeypatch, cash_balance: Decimal) -> ReplayEngine:
    engine = ReplayEngine.__new__(ReplayEngine)
    monkeypatch.setattr(
        ReplayEngine,
        "replay_to_date",
        lambda self, account_id, target_date: AccountState(
            account_id=account_id, cash_balance=cash_balance
        ),
    )
    return engine


def test_replay_snapshot_uses_broker_cash_when_the_account_is_broker_mapped(monkeypatch):
    engine = _engine(monkeypatch, Decimal("10.00"))
    monkeypatch.setattr(replay_engine, "_broker_cash_for", lambda *args: BROKER_CASH)

    snapshot = engine.build_snapshot_from_replay(18, TODAY, {})

    # The whole point of R-3: total and cash agree with the overview endpoint,
    # not with the older replay-derived figure.
    assert snapshot["cash_balance"] == 500.0
    assert snapshot["total_value"] == 500.0


def test_replay_snapshot_keeps_replay_cash_when_no_broker_authority(monkeypatch):
    engine = _engine(monkeypatch, Decimal("10.00"))
    monkeypatch.setattr(replay_engine, "_broker_cash_for", lambda *args: None)

    snapshot = engine.build_snapshot_from_replay(8, TODAY, {})

    # A CSV/legacy account must be byte-identical to the pre-R-3 behaviour.
    assert snapshot["cash_balance"] == 10.0
    assert snapshot["total_value"] == 10.0


def test_broker_cash_helper_is_defensive_and_returns_none_on_failure(monkeypatch):
    def explode(*args):
        raise RuntimeError("broker tables unavailable")

    monkeypatch.setattr(PortfolioRepository, "get_broker_cash_as_of", explode)

    assert replay_engine._broker_cash_for(18, TODAY, "CAD", None) is None


def test_get_cash_balance_prefers_broker_rows(monkeypatch):
    repo = PortfolioRepository.__new__(PortfolioRepository)
    monkeypatch.setattr(
        PortfolioRepository, "get_broker_cash_as_of", lambda self, *args: BROKER_CASH
    )

    assert repo.get_cash_balance(18, TODAY) == BROKER_CASH


def test_get_cash_balance_falls_back_to_the_transaction_sum():
    class Query:
        def select(self, *args, **kwargs):
            return self

        def eq(self, *args, **kwargs):
            return self

        def in_(self, *args, **kwargs):
            return self

        def lte(self, *args, **kwargs):
            return self

        def execute(self):
            return SimpleNamespace(
                data=[{"net_cash_amount": "30.00", "currency": "CAD"}]
            )

    class Client:
        def table(self, name):
            return Query()

    repo = PortfolioRepository(client=Client())

    assert repo.get_cash_balance(8, TODAY) == Decimal("30.00")


class _BrokerQuery:
    def __init__(self, client, name):
        self.client = client
        self.name = name

    def select(self, *args, **kwargs):
        return self

    def eq(self, *args, **kwargs):
        return self

    def in_(self, *args, **kwargs):
        return self

    def order(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    def execute(self):
        if self.name == "portfolio_broker_accounts":
            return SimpleNamespace(data=[{"broker_account_id": 5}])
        if self.name == "portfolio_sync_runs":
            return SimpleNamespace(data=[{"sync_run_id": 7, "started_at": None}])
        if self.name == "portfolio_broker_cash":
            return SimpleNamespace(data=self.client.rows)
        raise AssertionError(f"unexpected table {self.name}")


class _BrokerClient:
    def __init__(self, rows):
        self.rows = rows

    def table(self, name):
        return _BrokerQuery(self, name)


def test_a_batch_written_after_the_valuation_date_is_not_read():
    # A sync writes ``as_of`` in UTC; the overview and snapshot writers pass
    # ``now_utc().date()``. Same clock, same day, or "today's cash" vanishes.
    rows = [
        {
            "currency": "USD",
            "cash": 10,
            "source": "balances",
            "as_of": "2026-12-09T00:00:00+00:00",
        }
    ]
    repo = PortfolioRepository(client=_BrokerClient(rows))

    assert repo.get_broker_cash_as_of(18, date(2026, 12, 8), "USD", None) is None
    assert repo.get_broker_cash_as_of(18, date(2026, 12, 9), "USD", None) == Decimal(
        "10"
    )
