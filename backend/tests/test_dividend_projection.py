"""Behaviour tests for the live dividend projection and CSV dedupe.

Rules under test:
* only positive Dividend events become dividend rows,
* the row is keyed on the event id (so a re-sync cannot duplicate it),
* event reads page past the 1000-row PostgREST cap,
* the CSV writer upserts on (account_id, transaction_id) with ignore_duplicates.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from application.services.portfolio_service import sum_dividends_in_currency
from infrastructure.repositories.portfolio_repository import PortfolioRepository
from services.snaptrade import dividends


def _event(event_id: str, **data):
    base = {
        "activity_type": "Dividend",
        "activity_sub_type": "DIV",
        "symbol": "AAA",
        "currency": "CAD",
        "net_cash_amount": 1.25,
        "transaction_date": "2025-03-14",
        "company_id": 7,
    }
    base.update(data)
    return {"id": event_id, "data": base}


class _Query:
    def __init__(self, table: str, state: dict):
        self.table = table
        self.state = state
        self._range: tuple[int, int] | None = None

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, *_args, **_kwargs):
        return self

    def order(self, *_args, **_kwargs):
        return self

    def range(self, start: int, end: int):
        self._range = (start, end)
        return self

    def upsert(self, rows, on_conflict=None, ignore_duplicates=False):
        self.state["upserts"].append(
            {
                "rows": rows,
                "on_conflict": on_conflict,
                "ignore_duplicates": ignore_duplicates,
            }
        )
        return self

    def execute(self):
        if self.table == "portfolio_events":
            start, end = self._range or (0, len(self.state["events"]))
            return SimpleNamespace(data=self.state["events"][start : end + 1])
        return SimpleNamespace(data=[])


class _Client:
    def __init__(self, state: dict):
        self.state = state

    def table(self, name: str):
        return _Query(name, self.state)


def _patch(monkeypatch, events, page_size=2):
    state = {"events": events, "upserts": []}
    monkeypatch.setattr(dividends, "supabase", _Client(state))
    monkeypatch.setattr(dividends, "PAGE_SIZE", page_size)
    return state


def test_projects_only_positive_dividends_with_the_event_key(monkeypatch):
    events = [
        _event("e1"),
        _event("e2", activity_type="Interest", activity_sub_type="INTEREST"),
        _event("e3", net_cash_amount=-1.0),
        _event("e4", symbol=None),
        _event("e5", currency="USD", transaction_date="2024-12-31"),
    ]
    state = _patch(monkeypatch, events, page_size=10)

    considered = dividends.project_dividends_for_account(26)

    assert considered == 2
    assert len(state["upserts"]) == 1
    call = state["upserts"][0]
    assert call["on_conflict"] == "account_id,event_id"
    assert call["ignore_duplicates"] is True
    rows = call["rows"]
    assert [r["event_id"] for r in rows] == ["e1", "e5"]
    assert all(r["transaction_id"] is None for r in rows)
    assert rows[1]["currency"] == "USD"
    assert rows[1]["fiscal_year"] == 2024
    assert rows[1]["fiscal_month"] == 12


def test_event_read_pages_past_the_postgrest_cap(monkeypatch):
    events = [_event(f"e{i}") for i in range(5)]
    state = _patch(monkeypatch, events, page_size=2)

    considered = dividends.project_dividends_for_account(26)

    assert considered == 5
    assert len(state["upserts"][0]["rows"]) == 5


def test_no_dividend_events_means_no_write(monkeypatch):
    state = _patch(monkeypatch, [_event("e1", activity_type="Trade")], page_size=10)

    assert dividends.project_dividends_for_account(26) == 0
    assert state["upserts"] == []


class _DividendClient:
    def __init__(self):
        self.upsert_args = None

    def table(self, name: str):
        assert name == "portfolio_dividends"
        outer = self

        class _Q:
            def upsert(self, rows, on_conflict=None, ignore_duplicates=False):
                outer.upsert_args = {
                    "rows": rows,
                    "on_conflict": on_conflict,
                    "ignore_duplicates": ignore_duplicates,
                }
                return self

            def execute(self):
                return SimpleNamespace(data=[{"dividend_id": 1}])

        return _Q()


def test_csv_dividend_writer_is_idempotent():
    client = _DividendClient()
    repo = PortfolioRepository(client=client)

    inserted = repo.insert_dividends(
        [
            {
                "account_id": 9,
                "transaction_id": 4542,
                "symbol": "AAA",
                "payment_date": "2025-03-14",
                "amount": 1.25,
                "currency": "CAD",
                "fiscal_year": 2025,
                "fiscal_month": 3,
            }
        ]
    )

    assert inserted == 1
    assert client.upsert_args["on_conflict"] == "account_id,transaction_id"
    assert client.upsert_args["ignore_duplicates"] is True


class _FX:
    def get_rate(self, source: str, target: str, _as_of):
        return 1.4 if (source, target) == ("USD", "CAD") else None


def test_dividend_total_converts_each_row_to_the_display_currency():
    rows = [
        {"amount": 10, "currency": "CAD"},
        {"amount": 10, "currency": "USD"},
        {"amount": 10, "currency": "EUR"},  # no rate: leave unconverted
    ]

    total = sum_dividends_in_currency(rows, "CAD", _FX(), date(2026, 1, 1))

    assert total == Decimal("34.0")
