"""Regression tests for identity resolution at sync time.

Origin: `_resolve_companies` matched only `companies.ticker_symbol`, so a
broker feed naming the TSX-listed Apple CDR ``AAPL-TO`` created a second
company beside the existing ``AAPL`` CDR security (verified: 9 such duplicate
pairs, all unpriced). It also hardcoded ``exchange: None`` and therefore wrote
``UNKNOWN`` for every new company, discarding the vendor's MIC code.
"""
from types import SimpleNamespace

import pytest

from services.snaptrade import sync


class _Resp:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, table, db):
        self.table_name = table
        self.db = db
        self.filters = []
        self.limit_n = None
        self.op = "select"
        self.payload = None

    def select(self, *a, **k):
        self.op = "select"
        return self

    def insert(self, payload):
        self.op = "insert"
        self.payload = payload
        return self

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def in_(self, key, values):
        self.filters.append((key, set(values)))
        return self

    def limit(self, n):
        self.limit_n = n
        return self

    def execute(self):
        if self.op == "insert":
            self.db.inserted.append((self.table_name, self.payload))
            return _Resp([{**self.payload, "company_id": 9999}])
        rows = list(self.db.tables.get(self.table_name, []))
        for key, allowed in self.filters:
            if isinstance(allowed, set):
                rows = [r for r in rows if r.get(key) in allowed]
            else:
                rows = [r for r in rows if r.get(key) == allowed]
        if self.limit_n:
            rows = rows[: self.limit_n]
        return _Resp(rows)


class FakeDB:
    def __init__(self, tables):
        self.tables = tables
        self.inserted = []

    def table(self, name):
        return _Query(name, self)


def _activity(symbol, currency="CAD", exchange=None):
    return SimpleNamespace(symbol=symbol, currency=currency, exchange=exchange,
                           activity_type="Trade")


@pytest.fixture
def fake_db(monkeypatch):
    tables = {
        "companies": [{"ticker_symbol": "AQN-TO", "company_id": 3217}],
        "securities": [
            {"security_id": 3124, "company_id": 69, "symbol": "AAPL",
             "provider_symbol": "AAPL.NE", "exchange": "NEO", "kind": "CDR"},
            {"security_id": 3160, "company_id": 3160, "symbol": "BEP-UN",
             "provider_symbol": "BEP-UN.TO", "exchange": "TSX", "kind": "COMMON"},
        ],
    }
    db = FakeDB(tables)
    monkeypatch.setattr(sync, "supabase", db)
    return db


def test_cdr_broker_symbol_resolves_to_the_existing_cdr_security(fake_db):
    mapping = sync._resolve_companies([_activity("AAPL-TO")], [])
    assert mapping == {"AAPL-TO": 69}
    assert fake_db.inserted == [], "must not mint a duplicate company for a CDR"


def test_existing_ticker_is_used_directly(fake_db):
    mapping = sync._resolve_companies([_activity("AQN-TO")], [])
    assert mapping == {"AQN-TO": 3217}
    assert fake_db.inserted == []


def test_new_listing_is_created_with_the_vendor_exchange(fake_db):
    mapping = sync._resolve_companies([_activity("ENB-TO", exchange="XTSE")], [])
    assert mapping["ENB-TO"] == 9999
    assert len(fake_db.inserted) == 1
    payload = fake_db.inserted[0][1]
    assert payload["exchange"] == "TSX", "XTSE must be normalised, not stored raw"
    assert payload["currency"] == "CAD"


def test_unknown_exchange_is_recorded_as_unknown_not_crash(fake_db):
    mapping = sync._resolve_companies([_activity("ZZZ-TO")], [])
    assert mapping["ZZZ-TO"] == 9999
    assert fake_db.inserted[0][1]["exchange"] == "UNKNOWN"


def test_us_symbol_does_not_get_merged_into_a_canadian_listing(fake_db):
    """A bare US ticker must not resolve to a Canadian listing of the same base."""
    mapping = sync._resolve_companies([_activity("BEP-UN", currency="USD", exchange="NYQ")], [])
    # BEP-UN exists in companies? No - it exists as a security, so the exact
    # provider match (BEP-UN.TO) does not apply to a US listing either.
    assert mapping["BEP-UN"] == 9999
    assert fake_db.inserted[0][1]["exchange"] == "NYQ"
