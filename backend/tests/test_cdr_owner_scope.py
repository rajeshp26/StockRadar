"""Shared CDR classification must ignore test-user holdings.

Measured failure: company 45 (MSFT) is unanimously TOR across the real owner's
accounts, but a sandbox account (user 2306) holds it with no override, so the
global "unanimous" scan suppressed the CDR flag for the real user. Shared
derivations are now scoped to the configured owner's active accounts.
"""
from unittest.mock import MagicMock, patch

from shared.price_utils import get_cdr_maps_for_companies


class _Query:
    def __init__(self, data):
        self._data = data

    def select(self, *a, **k):
        return self

    def in_(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def execute(self):
        return MagicMock(data=self._data)


class _Client:
    def __init__(self, tables):
        self.tables = tables
        self.filters = []

    def table(self, name):
        return _FilteringQuery(self.tables.get(name, []), self.filters, name)


class _FilteringQuery(_Query):
    def __init__(self, data, filters, name):
        super().__init__(data)
        self._filters = filters
        self._name = name

    def eq(self, key, value):
        self._filters.append((self._name, key, value))
        return self

    def in_(self, key, values):
        allowed = set(values)
        self._data = [r for r in self._data if r.get(key) in allowed]
        return self

    def execute(self):
        return MagicMock(data=self._data)


def test_owner_scope_excludes_test_user_holdings():
    client = _Client({
        "companies": [{"company_id": 45, "cdr_ratio": 10.0}],
        "portfolio_holdings": [
            # owner (accounts 9, 26)
            {"account_id": 9, "company_id": 45, "exchange_override": "TOR"},
            {"account_id": 26, "company_id": 45, "exchange_override": "TOR"},
            # sandbox test user (account 18)
            {"account_id": 18, "company_id": 45, "exchange_override": None},
        ],
    })

    ratios, tor_cids = get_cdr_maps_for_companies(client, [45], account_ids=[9, 26])
    assert ratios == {45: 10.0}
    assert tor_cids == {45}, "the sandbox holding must not change the classification"


def test_global_scan_would_have_suppressed_the_flag():
    """Documents the bug: without a scope, the mixed holding wins."""
    client = _Client({
        "companies": [{"company_id": 45, "cdr_ratio": 10.0}],
        "portfolio_holdings": [
            {"account_id": 9, "company_id": 45, "exchange_override": "TOR"},
            {"account_id": 26, "company_id": 45, "exchange_override": "TOR"},
            {"account_id": 18, "company_id": 45, "exchange_override": None},
        ],
    })
    _ratios, tor_cids = get_cdr_maps_for_companies(client, [45], account_ids=[])
    assert tor_cids == set()


def test_no_owner_configured_falls_back_to_global():
    client = _Client({
        "companies": [{"company_id": 1, "cdr_ratio": 10.0}],
        "portfolio_holdings": [
            {"account_id": 9, "company_id": 1, "exchange_override": "TOR"},
        ],
    })
    with patch("shared.owner_scope.owner_account_ids", return_value=[]):
        _ratios, tor_cids = get_cdr_maps_for_companies(client, [1])
    assert tor_cids == {1}
