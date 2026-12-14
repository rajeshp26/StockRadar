"""Test tenants must not be computed as production.

Measured problem: seven users share the tables, six are e2e/sandbox accounts.
The daily snapshot job processed every account and the benchmark job every user,
so test portfolios were snapshotted and benchmarked as if they were real. They
are now excluded by an explicit ``users.is_test`` flag, not by email heuristics.
"""
from unittest.mock import MagicMock, patch

from shared.owner_scope import test_user_ids as _flag_test_users


class _Query:
    def __init__(self, data, raises=None):
        self._data = data
        self._raises = raises

    def select(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def execute(self):
        if self._raises:
            raise self._raises
        return MagicMock(data=self._data)


class _Client:
    def __init__(self, data, raises=None):
        self._data = data
        self._raises = raises

    def table(self, name):
        return _Query(self._data, self._raises)


def test_test_user_ids_reads_the_flag():
    client = _Client([{"user_id": 49}, {"user_id": 2306}])
    assert _flag_test_users(client) == {49, 2306}


def test_test_user_ids_is_empty_before_the_migration():
    client = _Client([], raises=RuntimeError("column users.is_test does not exist"))
    assert _flag_test_users(client) == set(), "a missing column must not break the batch"


def test_snapshot_accounts_exclude_test_tenants():
    from application.jobs.portfolio_snapshot_job import _production_accounts

    repo = MagicMock()
    repo.get_user_accounts_all.return_value = [
        {"account_id": 7, "user_id": 1},
        {"account_id": 10, "user_id": 49},
        {"account_id": 18, "user_id": 2306},
    ]
    repo.client = _Client([])
    with patch("shared.owner_scope.test_user_ids", return_value={49, 2306}):
        rows = _production_accounts(repo)
    assert [r["account_id"] for r in rows] == [7]


def test_benchmark_user_list_excludes_test_tenants():
    from application.jobs.benchmark_series_refresh_job import _active_user_ids

    repo = MagicMock()
    repo.get_user_accounts_all.return_value = [
        {"account_id": 7, "user_id": 1},
        {"account_id": 10, "user_id": 49},
        {"account_id": 18, "user_id": 2306},
    ]
    repo.client = _Client([])
    with patch("shared.owner_scope.test_user_ids", return_value={49, 2306}):
        assert _active_user_ids(repo) == [1]
