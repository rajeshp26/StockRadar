"""Regression tests for planner failure backoff, herd jitter, and the kill switch.

Origin: ``_check_and_plan`` updated only ``last_status``/``last_error`` on the
error path and never advanced ``next_due_at``, so a failing planner retried on
every 60s tick forever. Separately, all ten schedulers were registered within
the same second of process start and therefore shared one ``next_due_at``.
"""
import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def repo():
    r = MagicMock()
    r.get_all_scheduler_states.return_value = []
    r.count_consecutive_failures.return_value = 0
    r.enqueue_job.return_value = True
    return r


def _planner(repo):
    from application.schedulers.planner import SchedulerPlanner
    return SchedulerPlanner(scheduler_repo=repo)


def test_failure_schedules_a_retry_instead_of_reusing_the_tick(repo):
    async def boom():
        raise RuntimeError("provider down")

    async def run():
        p = _planner(repo)
        p.register("s", boom, interval_hours=24)
        await p._check_and_plan()
        return p

    p = asyncio.run(run())
    name, update = repo.update_scheduler_state.call_args[0]
    assert name == "s"
    assert update["last_status"] == "failed"
    retry_at = datetime.fromisoformat(update["next_due_at"])
    assert retry_at > datetime.now(UTC) + timedelta(minutes=4)


def test_backoff_grows_with_consecutive_failures(repo):
    async def boom():
        raise RuntimeError("provider down")

    async def run(prior):
        repo.reset_mock()
        repo.get_all_scheduler_states.return_value = []
        repo.count_consecutive_failures.return_value = prior
        p = _planner(repo)
        p.register("s", boom, interval_hours=24)
        await p._check_and_plan()
        return datetime.fromisoformat(repo.update_scheduler_state.call_args[0][1]["next_due_at"])

    now = datetime.now(UTC)
    first = asyncio.run(run(0))
    second = asyncio.run(run(1))
    third = asyncio.run(run(2))
    assert second > first > now
    assert third > second


def test_backoff_is_capped_at_the_interval(repo):
    async def boom():
        raise RuntimeError("down")

    async def run():
        repo.get_all_scheduler_states.return_value = []
        repo.count_consecutive_failures.return_value = 20
        p = _planner(repo)
        p.register("s", boom, interval_hours=1)
        await p._check_and_plan()
        return datetime.fromisoformat(repo.update_scheduler_state.call_args[0][1]["next_due_at"])

    now = datetime.now(UTC)
    retry_at = asyncio.run(run())
    # interval is 1h, the cap is 1h: never later than one interval, never now.
    assert now < retry_at <= now + timedelta(hours=1, seconds=2)


def test_state_row_disabled_false_is_a_kill_switch(repo):
    calls = []

    async def plan():
        calls.append(1)
        return []

    async def run():
        repo.get_all_scheduler_states.return_value = [
            {"scheduler_name": "s", "enabled": False, "next_due_at": None},
        ]
        p = _planner(repo)
        p.register("s", plan, interval_hours=24)
        await p._check_and_plan()

    asyncio.run(run())
    assert calls == []
    repo.enqueue_job.assert_not_called()


def test_success_does_not_overwrite_the_enabled_flag(repo):
    async def plan():
        return []

    async def run():
        p = _planner(repo)
        p.register("s", plan, interval_hours=24)
        await p._check_and_plan()

    asyncio.run(run())
    payload = repo.upsert_scheduler_state.call_args[0][0]
    assert "enabled" not in payload, (
        "writing enabled back from the registration flag would undo an "
        "operator's pause on the next successful run"
    )


def test_all_states_are_read_once_per_tick(repo):
    async def plan():
        return []

    async def run():
        p = _planner(repo)
        for i in range(10):
            p.register(f"s{i}", plan, interval_hours=24)
        await p._check_and_plan()

    asyncio.run(run())
    repo.get_all_scheduler_states.assert_called_once()
    repo.get_scheduler_state.assert_not_called()


def test_jitter_spreads_identical_intervals(repo):
    async def plan():
        return []

    async def run_once(name):
        repo.reset_mock()
        repo.get_all_scheduler_states.return_value = []
        p = _planner(repo)
        p.register(name, plan, interval_hours=24)
        await p._check_and_plan()
        return repo.upsert_scheduler_state.call_args[0][0]["next_due_at"]

    a = asyncio.run(run_once("a"))
    b = asyncio.run(run_once("b"))
    delta = abs((datetime.fromisoformat(a) - datetime.fromisoformat(b)).total_seconds())
    # Independent draws: not a guarantee, but two identical values means
    # jitter was not applied at all.
    assert delta > 0.0
