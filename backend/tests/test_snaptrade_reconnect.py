"""Reconnect semantics: durable identity, in-place rebind, supersede rules.

These exercise the production functions in ``services.snaptrade.sync`` directly.
The database is replaced with a recording fake; the *rules* are the contract,
and the live end-to-end run (callback -> PostgREST -> rebind -> sync) is the
separate stack-level evidence.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.snaptrade import sync
from services.snaptrade.identity import assign_occurrences, keys_for
from services.snaptrade.mapper import map_activity

FIXTURES = Path(__file__).parent / "fixtures" / "snaptrade"
DURABLE_KEY = "snaptrade:institution_account_id:SANDBOX001"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def individual_details() -> dict:
    return load("INDIVIDUAL_details.json")


def reconnected_accounts() -> dict[str, dict]:
    return {row["display_name"]: row for row in load("reconnect_accounts_all.json")["results"]}


# --------------------------------------------------------------- identity


def test_institution_identity_survives_a_new_account_id():
    first = individual_details()
    reconnected = reconnected_accounts()["Individual"]

    assert first["id"] != reconnected["id"]
    assert sync.account_identity(first) == ("institution_account_id", "SANDBOX001")
    assert sync.account_identity(reconnected) == ("institution_account_id", "SANDBOX001")
    assert sync.durable_key_for_account(first) == sync.durable_key_for_account(reconnected)


def test_persisted_identity_is_the_authority_for_the_durable_key():
    persisted = {
        "identity_source": "institution_account_id",
        "identity_value": "SANDBOX001",
        "snaptrade_account_id": "regenerated-id",
    }

    assert sync.durable_key_for_broker_account(persisted) == DURABLE_KEY


def test_legacy_mapping_without_a_stored_value_falls_back_to_its_persisted_id():
    legacy = {
        "identity_source": "snaptrade_account_id",
        "identity_value": None,
        "snaptrade_account_id": "legacy-id",
    }

    assert sync.durable_key_for_broker_account(legacy) == (
        "snaptrade:snaptrade_account_id:legacy-id"
    )


def test_masked_account_number_is_never_a_duplicate_signal():
    masked = {"institution_account_id": "SANDBOX-001", "number": "****-001"}
    unmasked = {"number": "ABC-123"}

    assert sync.account_signals(masked) == {"SANDBOX001"}
    assert sync.account_signals(unmasked) == {"ABC123"}


# --------------------------------------------- selecting one live authorization


def test_explicit_link_wins_and_background_run_keeps_the_bound_link(monkeypatch):
    auth_a = {"id": "a", "connection_id": "auth-a"}
    auth_b = {"id": "b", "connection_id": "auth-b"}

    # The caller scopes an explicit link to its authorization before selecting.
    assert sync._select_account_link(1, [auth_b], "auth-b") is auth_b

    monkeypatch.setattr(sync, "_bound_authorization_id", lambda *args: "auth-a")
    assert sync._select_account_link(1, [auth_b, auth_a], None) is auth_a

    monkeypatch.setattr(sync, "_bound_authorization_id", lambda *args: None)
    assert sync._select_account_link(1, [auth_b, auth_a], None) is auth_a


def test_identity_lookup_spans_every_connection_of_the_user(monkeypatch):
    seen = {}

    class Query:
        def select(self, *args, **kwargs):
            return self

        def in_(self, column, values):
            seen["in"] = (column, values)
            return self

        def eq(self, *args, **kwargs):
            return self

        def order(self, *args, **kwargs):
            return self

        def limit(self, *args, **kwargs):
            return self

        def execute(self):
            return SimpleNamespace(data=[{"broker_account_id": 5}])

    class Supabase:
        def table(self, name):
            return Query()

    monkeypatch.setattr(sync, "supabase", Supabase())
    monkeypatch.setattr(sync, "_user_connection_ids", lambda user_id: [5, 6])

    row = sync._find_broker_account_by_identity(1, "institution_account_id", "SANDBOX001")

    assert row == {"broker_account_id": 5}
    assert seen["in"] == ("connection_id", [5, 6])


# ----------------------------------------------------------- in-place rebind


class _RecordingTable:
    def __init__(self, log, name):
        self.log = log
        self.name = name
        self.op = None
        self.calls = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            if name in {"update", "insert"}:
                self.op = (name, args[0])
            return self

        return record

    def execute(self):
        self.log.append((self.name, self.op, self.calls))
        if self.op and self.op[0] == "insert":
            return SimpleNamespace(data=[{**self.op[1], "broker_account_id": 9}])
        return SimpleNamespace(data=[])


class _RecordingSupabase:
    def __init__(self):
        self.log = []

    def table(self, name):
        return _RecordingTable(self.log, name)


def _reconnected_account():
    account = reconnected_accounts()["Individual"]
    account = dict(account)
    account["kind"] = "investment"
    return account


def test_reconnect_moves_the_existing_mapping_in_place(monkeypatch):
    existing = {
        "broker_account_id": 5,
        "connection_id": 6,
        "account_id": 18,
        "activities_cursor": "2026-12-01",
        "position_authority": True,
    }
    fake = _RecordingSupabase()
    monkeypatch.setattr(sync, "supabase", fake)
    monkeypatch.setattr(sync, "_find_broker_account_by_identity", lambda *args: existing)

    row, previous = sync._upsert_broker_account(
        user_id=1,
        connection_id=7,
        account_id=18,
        account=_reconnected_account(),
    )

    assert row["broker_account_id"] == 5
    assert row["connection_id"] == 7
    assert row["snaptrade_account_id"] == reconnected_accounts()["Individual"]["id"]
    assert row["activities_cursor"] == "2026-12-01"
    assert row["position_authority"] is True
    assert previous == 6

    table, op, calls = fake.log[-1]
    assert (table, op[0]) == ("portfolio_broker_accounts", "update")
    assert ("eq", ("broker_account_id", 5), {}) in calls
    assert op[1]["connection_id"] == 7


def test_rebinding_to_the_same_connection_reports_no_supersede(monkeypatch):
    existing = {"broker_account_id": 5, "connection_id": 7, "account_id": 18}
    monkeypatch.setattr(sync, "supabase", _RecordingSupabase())
    monkeypatch.setattr(sync, "_find_broker_account_by_identity", lambda *args: existing)

    _, previous = sync._upsert_broker_account(
        user_id=1, connection_id=7, account_id=18, account=_reconnected_account()
    )

    assert previous is None


def test_unknown_account_is_inserted(monkeypatch):
    fake = _RecordingSupabase()
    monkeypatch.setattr(sync, "supabase", fake)
    monkeypatch.setattr(sync, "_find_broker_account_by_identity", lambda *args: None)

    row, previous = sync._upsert_broker_account(
        user_id=1, connection_id=7, account_id=18, account=_reconnected_account()
    )

    assert row["broker_account_id"] == 9
    assert previous is None
    assert fake.log[-1][1][0] == "insert"


def test_portfolio_account_is_reused_and_its_external_id_normalised(monkeypatch):
    fake = _RecordingSupabase()
    monkeypatch.setattr(sync, "supabase", fake)
    monkeypatch.setattr(
        sync,
        "_find_broker_account_by_identity",
        lambda *args: {"account_id": 18},
    )

    account_id = sync._portfolio_account(
        user_id=1, brokerage_id=1, account=individual_details()
    )

    assert account_id == 18
    table, op, calls = fake.log[-1]
    assert (table, op[0]) == ("portfolio_accounts", "update")
    assert op[1] == {"account_external_id": DURABLE_KEY}
    assert ("eq", ("account_id", 18), {}) in calls


def test_new_account_stores_the_durable_key(monkeypatch):
    captured = {}

    class FakeRepo:
        def get_or_create_account(self, **kwargs):
            captured.update(kwargs)
            return {"account_id": 20}

    monkeypatch.setattr(sync, "supabase", _RecordingSupabase())
    monkeypatch.setattr(sync, "_find_broker_account_by_identity", lambda *args: None)
    monkeypatch.setattr(sync, "PortfolioRepository", lambda: FakeRepo())

    account_id = sync._portfolio_account(
        user_id=1, brokerage_id=1, account=individual_details()
    )

    assert account_id == 20
    assert captured["account_external_id"] == DURABLE_KEY
    assert captured["currency"] == "USD"
    assert captured["account_name"] == "Individual"


# ------------------------------------------------------------------ supersede


def test_only_a_connection_that_lost_its_last_account_is_superseded(monkeypatch):
    remaining = {1: True, 2: False}
    updates = []

    class Table:
        def __init__(self, name):
            self.name = name
            self.connection_id = None
            self.payload = None
            self.revoked_filter = False

        def select(self, *args, **kwargs):
            return self

        def eq(self, column, value):
            if column == "connection_id":
                self.connection_id = value
            return self

        def neq(self, column, value):
            if (column, value) == ("status", "revoked"):
                self.revoked_filter = True
            return self

        def limit(self, *args, **kwargs):
            return self

        def update(self, payload):
            self.payload = payload
            return self

        def execute(self):
            if self.name == "portfolio_broker_accounts":
                has_rows = remaining.get(self.connection_id, False)
                return SimpleNamespace(data=[{"broker_account_id": 1}] if has_rows else [])
            updates.append((self.connection_id, self.payload, self.revoked_filter))
            return SimpleNamespace(data=[])

    class Supabase:
        def table(self, name):
            return Table(name)

    monkeypatch.setattr(sync, "supabase", Supabase())

    sync._mark_superseded({1, 2})

    assert [update[0] for update in updates] == [2]
    _connection_id, payload, revoked_filter = updates[0]
    assert payload["status"] == "superseded"
    # Revocation is the stronger fact and is never overwritten.
    assert revoked_filter is True


def test_a_superseded_connection_is_not_refreshed_back_to_active(monkeypatch):
    class Query:
        def select(self, *args, **kwargs):
            return self

        def eq(self, *args, **kwargs):
            return self

        def limit(self, *args, **kwargs):
            return self

        def execute(self):
            return SimpleNamespace(
                data=[{"snaptrade_authorization_id": "auth-1", "status": "superseded"}]
            )

    class Supabase:
        def table(self, name):
            return Query()

    monkeypatch.setattr(sync, "supabase", Supabase())
    monkeypatch.setattr(
        sync,
        "SnapTradeClient",
        lambda *args, **kwargs: pytest.fail("a superseded link must not call the vendor"),
    )

    assert sync.refresh_connection_status(5) == "superseded"


# ------------------------------------------------------------ duplicate advice


def test_duplicate_detection_only_warns_across_sources(monkeypatch):
    rows = [
        {"account_id": 18, "account_external_id": "snaptrade:institution_account_id:SANDBOX001"},
        {"account_id": 8, "account_external_id": "SANDBOX-001"},
        {"account_id": 9, "account_external_id": "****-001"},
    ]

    class Query:
        def select(self, *args, **kwargs):
            return self

        def eq(self, *args, **kwargs):
            return self

        def execute(self):
            return SimpleNamespace(data=rows)

    class Supabase:
        def table(self, name):
            return Query()

    monkeypatch.setattr(sync, "supabase", Supabase())

    duplicate = sync.detect_duplicate_account(1, individual_details())

    assert duplicate["warning"] == "duplicate_account"
    assert duplicate["account_id"] == 8
    assert duplicate["matched_signal"] == "SANDBOX001"


# -------------------------------------------------------------- replay keys


def test_replay_keys_converge_regardless_of_page_order():
    activities = load("INDIVIDUAL_transactions_p0.json")["data"]
    rows = []
    for activity in activities:
        mapped, reason = map_activity(activity, DURABLE_KEY)
        if reason is None:
            rows.extend(mapped)

    forward = keys_for(rows)
    backward = keys_for(list(reversed(rows)))

    assert sorted(forward) == sorted(backward)
    assert forward == keys_for(rows)


def test_genuinely_identical_rows_get_distinct_occurrences():
    activity = next(
        row
        for row in load("INDIVIDUAL_transactions_p0.json")["data"]
        if row["type"] == "BUY" and row.get("instrument", {}).get("symbol") == "AAPL"
    )
    row = map_activity(activity, DURABLE_KEY)[0][0]

    keys = [key for _, key in assign_occurrences([row, row])]

    assert keys[0].endswith("_0") and keys[1].endswith("_1")
    assert len(set(keys)) == 2
