"""Job-handler failure semantics (design §13).

The run row is persisted before the job exists so ``GET /sync/{run_id}`` always
has something to report. That guarantee only holds if a failure *before*
``_sync_account`` records itself: otherwise the run stays ``pending`` while the
engine retries or dead-letters the job.
"""
from __future__ import annotations

import pytest

from services.snaptrade import job_handler


class _FakeClient:
    def close(self) -> None:
        pass


def test_execute_failure_marks_the_persisted_run_failed_then_reraises(monkeypatch):
    failed: list[tuple[int, str]] = []
    monkeypatch.setattr(
        job_handler,
        "execute_sync_run",
        lambda run_id: (_ for _ in ()).throw(RuntimeError("404 Account not found")),
    )
    monkeypatch.setattr(job_handler, "_fail_run", lambda run_id, error: failed.append((run_id, error)))

    with pytest.raises(RuntimeError, match="404 Account not found"):
        job_handler._run_sync(
            {"payload": {"broker_account_id": 5, "sync_run_id": 99, "trigger": "manual"}}
        )

    assert failed == [(99, "404 Account not found")]


def test_degraded_connection_fails_the_run_without_calling_the_vendor(monkeypatch):
    monkeypatch.setattr(job_handler, "_connection_id_for_broker_account", lambda _: 6)
    monkeypatch.setattr(job_handler, "refresh_connection_status", lambda _: "degraded")
    monkeypatch.setattr(
        job_handler,
        "execute_sync_run",
        lambda _: pytest.fail("a degraded connection must not be synced"),
    )
    failed: list[tuple[int, str]] = []
    monkeypatch.setattr(job_handler, "_fail_run", lambda run_id, error: failed.append((run_id, error)))

    result = job_handler._run_sync(
        {
            "payload": {
                "broker_account_id": 5,
                "sync_run_id": 7,
                "trigger": "webhook",
                "reason": "connection_updated",
            }
        }
    )

    assert failed == [(7, "connection_degraded")]
    assert result == {"sync_run_id": 7, "status": "failed", "error": "connection_degraded"}


def test_refresh_for_another_users_authorization_writes_nothing(monkeypatch):
    """A test account's link must never be rebound into the configured owner.

    `_run_connection_refresh` creates accounts under the configured Personal
    owner, so a webhook for another user's authorization would move their
    brokerage accounts into the owner's portfolio. It has to refuse instead.
    """
    monkeypatch.setattr(job_handler, "resolve_owner_user_id", lambda: 1)
    monkeypatch.setattr(job_handler, "_connection_owner", lambda _: 2306)
    monkeypatch.setattr(
        job_handler,
        "map_snaptrade_accounts",
        lambda **_: pytest.fail("must not map accounts for another user's authorization"),
    )
    monkeypatch.setattr(
        job_handler,
        "SnapTradeClient",
        lambda: pytest.fail("must not call the vendor for another user's authorization"),
    )

    result = job_handler._run_connection_refresh(
        {"payload": {"authorization_id": "566c1cf4-f3a4-4809-9a70-027db672a992"}}
    )

    assert result["status"] == "skipped"
    assert result["reason"] == "connection_belongs_to_another_user"
    assert result["owner_user_id"] == 2306


def test_refresh_for_a_brand_new_authorization_still_runs(monkeypatch):
    """No connection row yet = the owner's own new link, which must proceed."""
    monkeypatch.setattr(job_handler, "resolve_owner_user_id", lambda: 1)
    monkeypatch.setattr(job_handler, "_connection_owner", lambda _: None)
    monkeypatch.setattr(job_handler, "SnapTradeClient", lambda: _FakeClient())
    monkeypatch.setattr(
        job_handler,
        "map_snaptrade_accounts",
        lambda **_: {"accounts": [], "warnings": [], "superseded_connections": []},
    )

    result = job_handler._run_connection_refresh({"payload": {"authorization_id": "new-auth"}})

    assert result["accounts"] == 0
    assert result["authorization_id"] == "new-auth"
    assert "reason" not in result
