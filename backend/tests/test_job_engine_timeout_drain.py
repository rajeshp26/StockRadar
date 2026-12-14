"""Regression tests for job execution timeouts and graceful drain.

Origin: ``_execute_job`` awaited the handler with no deadline (a stalled
provider call held a worker forever while its own lease renewal kept the job
alive), and ``scheduler_worker`` cancelled the pool immediately on shutdown, so
a handler was interrupted mid-write and its job stayed ``running``.
"""
import asyncio

import pytest

from application.jobs.job_engine import JobEngine


class FakeRepo:
    def __init__(self, jobs=None):
        self.jobs = list(jobs or [])
        self.claimed = 0
        self.completed = []
        self.failed = []
        self.attempts = []

    def claim_job(self, worker_id, lease_ttl_minutes=30):
        self.claimed += 1
        return self.jobs.pop(0) if self.jobs else None

    def record_attempt(self, job_id, attempt, status, error=None, duration_ms=None):
        self.attempts.append((job_id, attempt, status))

    def complete_job(self, job_id, worker_id, lease_token):
        self.completed.append(job_id)
        return True

    def fail_job(self, job_id, worker_id, lease_token, error, backoff_minutes=5,
                 max_attempts_override=None):
        self.failed.append((job_id, error))
        return "pending"

    def renew_job_lease(self, **kwargs):
        return True


def _job(job_id="j1", job_type="test_job"):
    return {"id": job_id, "job_type": job_type, "lease_token": "tok", "attempts": 0}


def test_handler_timeout_fails_the_job():
    async def hang(_job):
        await asyncio.sleep(60)

    async def run():
        repo = FakeRepo()
        eng = JobEngine(scheduler_repo=repo, worker_id="w")
        eng.register_handler("test_job", hang, timeout_seconds=0.2)
        await eng.execute_job(_job())
        return repo

    repo = asyncio.run(run())
    assert repo.completed == []
    assert len(repo.failed) == 1
    assert "timed out" in repo.failed[0][1]


def test_handler_within_timeout_completes():
    async def quick(_job):
        await asyncio.sleep(0.01)
        return {}

    async def run():
        repo = FakeRepo()
        eng = JobEngine(scheduler_repo=repo, worker_id="w")
        eng.register_handler("test_job", quick, timeout_seconds=5)
        await eng.execute_job(_job())
        return repo

    repo = asyncio.run(run())
    assert repo.completed == ["j1"]
    assert repo.failed == []


def test_stop_drains_inflight_job_before_exit():
    started = asyncio.Event()
    finished = asyncio.Event()

    async def slow(_job):
        started.set()
        await asyncio.sleep(0.25)
        finished.set()

    async def run():
        repo = FakeRepo([_job()])
        eng = JobEngine(scheduler_repo=repo, worker_id="w")
        eng.register_handler("test_job", slow, timeout_seconds=30)
        pool = asyncio.create_task(eng.run_worker_pool(concurrency=1))
        await asyncio.wait_for(started.wait(), 2)
        aborted = await eng.stop(drain_timeout_seconds=5)
        await asyncio.wait_for(pool, 5)
        return repo, aborted

    repo, aborted = asyncio.run(run())
    assert aborted == 0
    assert finished.is_set(), "in-flight handler must be allowed to finish"
    assert repo.completed == ["j1"]
    assert repo.failed == []


def test_stop_aborts_after_deadline():
    async def hang(_job):
        await asyncio.sleep(30)

    async def run():
        repo = FakeRepo([_job()])
        eng = JobEngine(scheduler_repo=repo, worker_id="w")
        eng.register_handler("test_job", hang, timeout_seconds=60)
        pool = asyncio.create_task(eng.run_worker_pool(concurrency=1))
        await asyncio.sleep(0.2)          # let the worker claim and start
        aborted = await eng.stop(drain_timeout_seconds=0.2)
        await asyncio.wait_for(pool, 5)   # pool shuts down cleanly
        return repo, aborted

    repo, aborted = asyncio.run(run())
    assert aborted == 1
    assert repo.completed == []


def test_worker_stops_claiming_after_stop_request():
    async def run():
        repo = FakeRepo()
        eng = JobEngine(scheduler_repo=repo, worker_id="w")
        pool = asyncio.create_task(eng.run_worker_pool(concurrency=1))
        await asyncio.sleep(0.1)
        eng.request_stop()
        await asyncio.wait_for(pool, 5)
        first = repo.claimed
        await asyncio.sleep(0.3)
        return first, repo.claimed

    first, after = asyncio.run(run())
    assert first >= 1
    assert after == first, "worker claimed a job after stop was requested"
