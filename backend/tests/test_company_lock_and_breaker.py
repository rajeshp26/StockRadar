"""Regression tests for the company lock and the price-failure breaker.

Origin: the v3 planner path called ``MarketDataRefreshScheduler._process_company``
directly from ``scheduler_worker.handle_company_refresh``, bypassing the
per-company lock and the ``consecutive_price_failures`` filter that the v2
``_refresh_cycle`` applied. Verified in production: 39 of 42 broker-notation
holdings had no price, re-attempted on every cycle.
"""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import scheduler_worker


def _job(scopes=("market_data",), company_id=3217, job_id="job-1"):
    return {
        "id": job_id,
        "payload": {"company_id": company_id, "ticker_symbol": "AQN-TO", "scopes": list(scopes)},
    }


class FakeLockRepo:
    def __init__(self, acquired=True):
        self.acquired = acquired
        self.acquire_calls = []
        self.release_calls = []

    async def acquire_company_lock(self, **kwargs):
        self.acquire_calls.append(kwargs)
        return self.acquired

    async def release_company_lock(self, company_id, owner_id):
        self.release_calls.append((company_id, owner_id))


def test_handler_acquires_and_releases_the_company_lock():
    lock = FakeLockRepo()
    with patch("infrastructure.repositories.financial_repository.SupabaseFinancialRepository", return_value=lock):
        with patch.object(scheduler_worker, "_handle_company_refresh_market_data", AsyncMock(return_value={})):
            asyncio.run(scheduler_worker.handle_company_refresh(_job()))

    assert len(lock.acquire_calls) == 1
    call = lock.acquire_calls[0]
    assert call["company_id"] == 3217
    assert call["owner_id"] == "job:job-1"
    assert call["ttl_seconds"] >= 1800
    assert lock.release_calls == [(3217, "job:job-1")]


def test_handler_defers_when_the_lock_is_held():
    lock = FakeLockRepo(acquired=False)
    market = AsyncMock(return_value={})
    with patch("infrastructure.repositories.financial_repository.SupabaseFinancialRepository", return_value=lock):
        with patch.object(scheduler_worker, "_handle_company_refresh_market_data", market):
            with pytest.raises(RuntimeError, match="deferred"):
                asyncio.run(scheduler_worker.handle_company_refresh(_job()))

    market.assert_not_called()
    assert lock.release_calls == []


def test_handler_releases_the_lock_when_a_scope_raises():
    lock = FakeLockRepo()
    boom = AsyncMock(side_effect=RuntimeError("provider exploded"))
    with patch("infrastructure.repositories.financial_repository.SupabaseFinancialRepository", return_value=lock):
        with patch.object(scheduler_worker, "_handle_company_refresh_market_data", boom):
            with pytest.raises(RuntimeError, match="provider exploded"):
                asyncio.run(scheduler_worker.handle_company_refresh(_job()))

    assert lock.release_calls == [(3217, "job:job-1")]


def test_plan_excludes_companies_over_the_failure_threshold():
    from application.schedulers.market_data_scheduler import MarketDataRefreshScheduler

    sched = MarketDataRefreshScheduler.__new__(MarketDataRefreshScheduler)
    sched.skipped_symbols = set()
    sched.max_price_failures = 10
    sched.financial_repo = MagicMock()
    sched.financial_repo.get_active_companies_for_market_data = AsyncMock(return_value=[
        {"company_id": 1, "ticker_symbol": "GOOD", "consecutive_price_failures": 0},
        {"company_id": 2, "ticker_symbol": "BAD", "consecutive_price_failures": 48},
        {"company_id": 3, "ticker_symbol": "EDGE", "consecutive_price_failures": 9},
    ])

    jobs = asyncio.run(sched.plan())
    assert {j["resource_id"] for j in jobs} == {"1", "3"}
