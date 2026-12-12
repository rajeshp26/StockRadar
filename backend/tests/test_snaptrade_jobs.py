"""Enqueue semantics for SnapTrade sync jobs (design §13, PR-1).

The run row is created before the job so the API can return an id. That only
holds if every branch says honestly whether *this* run will execute:

* a queued job keeps the run it already points at, and the caller discards its
  own run (overwriting it would leave the earlier run pending forever);
* a running job coalesces without claiming anything;
* a fresh job claims the run it was given.
"""
from __future__ import annotations

import pytest

from services.snaptrade import jobs


class FakeQuery:
    def __init__(self, store: FakeSupabase, table: str) -> None:
        self.store = store
        self.table_name = table
        self.operation = "select"
        self.filters: list[tuple[str, str, object]] = []
        self.payload: dict | None = None

    # builder ------------------------------------------------------------
    def select(self, *_args, **_kwargs):
        return self

    def update(self, payload: dict):
        self.operation = "update"
        self.payload = payload
        return self

    def insert(self, payload: dict):
        self.operation = "insert"
        self.payload = payload
        return self

    def delete(self):
        self.operation = "delete"
        return self

    def eq(self, column: str, value: object):
        self.filters.append(("eq", column, value))
        return self

    def in_(self, column: str, values: object):
        self.filters.append(("in", column, values))
        return self

    def limit(self, _value: int):
        return self

    # execution ----------------------------------------------------------
    def execute(self):
        self.store.calls.append((self.operation, self.table_name, self.payload, list(self.filters)))
        if self.operation == "insert":
            self.store.inserted.append(self.payload)
            if self.store.insert_error is not None:
                raise self.store.insert_error
            return type("Result", (), {"data": [{"id": "job-new"}]})()
        if self.operation == "update":
            matches = self.store.update_matches
            self.store.updated.append((self.payload, list(self.filters)))
            return type("Result", (), {"data": [{"id": "job-1"}] if matches else []})()
        return type("Result", (), {"data": list(self.store.active)})()


class FakeSupabase:
    def __init__(self, active: list[dict] | None = None) -> None:
        self.active = active or []
        self.update_matches = True
        self.insert_error: Exception | None = None
        self.inserted: list[dict] = []
        self.updated: list[tuple[dict, list]] = []
        self.calls: list[tuple] = []

    def table(self, name: str) -> FakeQuery:
        return FakeQuery(self, name)


def test_pending_job_keeps_its_run_and_the_caller_is_not_claimed(monkeypatch):
    fake = FakeSupabase(
        active=[{"id": "job-1", "status": "pending", "payload": {"sync_run_id": 33, "trigger": "manual"}}]
    )
    monkeypatch.setattr(jobs, "supabase", fake)

    outcome = jobs.enqueue_snaptrade_sync(
        broker_account_id=6, trigger="webhook", reason="account_holdings_updated", sync_run_id=41
    )

    assert outcome.status == jobs.COALESCED
    assert outcome.run_claimed is False
    payload, filters = fake.updated[0]
    assert payload["payload"]["sync_run_id"] == 33, "the queued job must keep the run it will execute"
    assert payload["payload"]["trigger"] == "webhook"
    assert payload["payload"]["reason"] == "account_holdings_updated"
    assert ("eq", "status", "pending") in filters, "the update must not touch a job the worker claimed"


def test_pending_job_claimed_by_the_worker_mid_update_does_not_claim_the_run(monkeypatch):
    fake = FakeSupabase(
        active=[{"id": "job-1", "status": "pending", "payload": {"sync_run_id": 33}}]
    )
    fake.update_matches = False  # the conditional update lost the race
    monkeypatch.setattr(jobs, "supabase", fake)

    outcome = jobs.enqueue_snaptrade_sync(
        broker_account_id=6, trigger="manual", reason="user_request", sync_run_id=41
    )

    assert outcome.status == jobs.COALESCED
    assert outcome.run_claimed is False


def test_running_job_coalesces_without_writing_a_follow_up_row(monkeypatch):
    fake = FakeSupabase(
        active=[{"id": "job-1", "status": "running", "payload": {"sync_run_id": 33}}]
    )
    monkeypatch.setattr(jobs, "supabase", fake)

    outcome = jobs.enqueue_snaptrade_sync(
        broker_account_id=6, trigger="manual", reason="user_request", sync_run_id=41
    )

    assert outcome.status == jobs.COALESCED
    assert outcome.run_claimed is False
    assert fake.inserted == []
    assert fake.updated == [], "a running job is never mutated"


def test_fresh_job_claims_the_run_it_was_given(monkeypatch):
    fake = FakeSupabase()
    monkeypatch.setattr(jobs, "supabase", fake)

    outcome = jobs.enqueue_snaptrade_sync(
        broker_account_id=6, trigger="initial", reason="initial_sync", sync_run_id=7
    )

    assert outcome.status == jobs.ENQUEUED
    assert outcome.run_claimed is True
    assert fake.inserted[0]["payload"]["sync_run_id"] == 7
    assert fake.inserted[0]["dedupe_key"] == "snaptrade_sync:6"


def test_unique_index_race_is_coalescing_never_a_5xx(monkeypatch):
    fake = FakeSupabase()
    fake.insert_error = Exception('duplicate key value violates unique constraint "idx_active_jobs_dedupe"')
    monkeypatch.setattr(jobs, "supabase", fake)

    outcome = jobs.enqueue_snaptrade_sync(
        broker_account_id=6, trigger="webhook", reason="account_holdings_updated", sync_run_id=7
    )

    assert outcome.status == jobs.COALESCED
    assert outcome.run_claimed is False


def test_a_real_insert_failure_still_raises(monkeypatch):
    fake = FakeSupabase()
    fake.insert_error = RuntimeError("connection reset")
    monkeypatch.setattr(jobs, "supabase", fake)

    with pytest.raises(RuntimeError, match="connection reset"):
        jobs.enqueue_snaptrade_sync(broker_account_id=6, trigger="manual", reason="user_request")
