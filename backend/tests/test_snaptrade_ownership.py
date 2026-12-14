"""Ownership-scope handling for brokerage connections.

Origin: a sync run whose connection belonged to a different app user raised a
generic config error. The engine classified it as ``code_exception``, retried
twice and dead-lettered it — even though no retry can change ownership. Two such
dead letters existed in production.
"""
import asyncio
from unittest.mock import MagicMock, patch

from application.jobs.job_engine import classify_failure
from services.snaptrade import job_handler


def test_ownership_error_is_terminal_not_retryable():
    assert classify_failure(
        "sync run belongs to a connection outside the configured Personal owner"
    ) == "data_validation"


def test_ownership_error_is_reported_as_skipped_not_raised():
    from services.snaptrade.sync import SnapTradeOwnershipError

    with patch.object(job_handler, "execute_sync_run",
                      side_effect=SnapTradeOwnershipError("outside the configured Personal owner")), \
         patch.object(job_handler, "_fail_run") as fail_run:
        result = job_handler._run_sync({
            "id": "job-1",
            "payload": {"broker_account_id": 6, "sync_run_id": 173, "trigger": "manual"},
        })

    assert result["status"] == "skipped"
    assert result["reason"] == "connection_belongs_to_another_user"
    fail_run.assert_called_once()
    assert "configured Personal owner" in fail_run.call_args[0][1]


def test_scoped_sync_out_of_scope_does_not_map_accounts():
    from services.snaptrade import sync as sync_mod

    chain = MagicMock()
    chain.select.return_value = chain
    chain.eq.return_value = chain
    chain.limit.return_value = chain
    chain.execute.return_value = MagicMock(
        data=[{"snaptrade_authorization_id": "auth-1", "user_id": 2306}]
    )

    with patch.object(sync_mod, "supabase") as sb, \
         patch.object(sync_mod, "assert_paper_policy"), \
         patch.object(sync_mod, "resolve_owner_user_id", return_value=1), \
         patch.object(sync_mod, "map_snaptrade_accounts") as mapping, \
         patch.object(sync_mod, "SnapTradeClient"):
        sb.table.return_value = chain
        result = sync_mod.sync_all(connection_id=6)

    mapping.assert_not_called()
    assert "connection_out_of_scope" in result["warnings"]
