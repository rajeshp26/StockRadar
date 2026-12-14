"""Regression tests for attempt accounting.

Origin: ``claim_job`` increments ``attempts``, then ``fail_job`` added one to
it again, so ``max_attempts=3`` dead-lettered after two executions. Verified in
production: 1000 of 1000 dead letters had ``attempts=2, max_attempts=3``.
Also covered: the per-class cap declared in ``BACKOFF_RULES`` was never read,
and a lease expiry reset the job without ever reaching the cap.
"""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from application.jobs.job_engine import JobEngine


def _resp(data):
    r = MagicMock()
    r.data = data
    return r


@pytest.fixture(autouse=True)
def mock_supabase():
    with patch("infrastructure.repositories.scheduler_repository.supabase") as m:
        t = m.table.return_value
        for meth in ["select", "eq", "lt", "single", "update", "insert", "upsert", "delete"]:
            getattr(t, meth).return_value = t
        yield m


@pytest.fixture
def repo():
    from infrastructure.repositories.scheduler_repository import SchedulerRepository
    return SchedulerRepository()


def test_max_attempts_allows_exactly_max_attempts(repo, mock_supabase):
    """attempts=3 with max=3 must be the dead-letter boundary, not attempts=2."""
    for attempts, expected in [(1, "pending"), (2, "pending"), (3, "dead_letter")]:
        mock_supabase.table.return_value.execute.side_effect = [
            _resp({"attempts": attempts, "max_attempts": 3}),
            _resp([{"id": "j1"}]),
        ]
        status = repo.fail_job("j1", "w", "tok", "boom", backoff_minutes=5)
        assert status == expected, f"attempts={attempts}"


def test_class_cap_override_dead_letters_immediately(repo, mock_supabase):
    mock_supabase.table.return_value.execute.side_effect = [
        _resp({"attempts": 1, "max_attempts": 3}),
        _resp([{"id": "j1"}]),
    ]
    status = repo.fail_job(
        "j1", "w", "tok", "invalid payload", max_attempts_override=1
    )
    assert status == "dead_letter"


def test_class_cap_cannot_raise_the_job_cap(repo, mock_supabase):
    """min(job cap, class cap): a class of 3 must not extend a job capped at 1."""
    mock_supabase.table.return_value.execute.side_effect = [
        _resp({"attempts": 1, "max_attempts": 1}),
        _resp([{"id": "j1"}]),
    ]
    status = repo.fail_job("j1", "w", "tok", "x", max_attempts_override=3)
    assert status == "dead_letter"


def test_reclaim_requeues_while_attempts_remain(repo, mock_supabase):
    mock_supabase.table.return_value.execute.side_effect = [
        _resp([{"id": "j1", "lease_owner": "w", "lease_token": "t",
                "leased_until": "x", "attempts": 1, "max_attempts": 3}]),
        _resp([{"id": "j1"}]),
    ]
    assert repo.reclaim_expired_leases() == 1
    payload = mock_supabase.table.return_value.update.call_args[0][0]
    assert payload["status"] == "pending"


def test_reclaim_dead_letters_when_attempts_exhausted(repo, mock_supabase):
    """A payload that kills the process must not be reclaimed forever."""
    mock_supabase.table.return_value.execute.side_effect = [
        _resp([{"id": "j1", "lease_owner": "w", "lease_token": "t",
                "leased_until": "x", "attempts": 3, "max_attempts": 3}]),
        _resp([{"id": "j1"}]),
    ]
    assert repo.reclaim_expired_leases() == 1
    payload = mock_supabase.table.return_value.update.call_args[0][0]
    assert payload["status"] == "dead_letter"
    assert "lease expired" in payload["last_error"]


def test_engine_records_the_claim_attempt_number():
    async def run():
        repo = MagicMock()
        repo.record_attempt = MagicMock()
        repo.complete_job = MagicMock(return_value=True)
        repo.renew_job_lease = MagicMock(return_value=True)
        eng = JobEngine(scheduler_repo=repo, worker_id="w")
        eng.register_handler("t", AsyncMock(return_value={}))
        # claim_job returns the row AFTER incrementing attempts
        await eng.execute_job({"id": "j1", "job_type": "t", "lease_token": "k", "attempts": 1})
        return repo

    repo = asyncio.run(run())
    starts = [
        (c.args[:3] if len(c.args) >= 3 else (c.kwargs.get("job_id"), c.kwargs.get("attempt"), c.kwargs.get("status")))
        for c in repo.record_attempt.call_args_list
    ]
    running = [s for s in starts if s[2] == "running"]
    assert running and running[0][1] == 1


def test_engine_passes_the_class_attempt_cap():
    async def run():
        repo = MagicMock()
        repo.record_attempt = MagicMock()
        repo.fail_job = MagicMock(return_value="dead_letter")
        repo.renew_job_lease = MagicMock(return_value=True)
        eng = JobEngine(scheduler_repo=repo, worker_id="w")
        eng.register_handler("t", AsyncMock(side_effect=ValueError("invalid payload")))
        await eng.execute_job({"id": "j1", "job_type": "t", "lease_token": "k", "attempts": 1})
        return repo

    repo = asyncio.run(run())
    kwargs = repo.fail_job.call_args[1]
    assert kwargs["max_attempts_override"] == 1  # data_validation class
