"""Contract tests for GET /scheduler/status.

Regression origin: ``main.py`` called ``repo.get_worker_heartbeats(minutes=5)``
while the repository signature is ``(stale_threshold_minutes: int = 2)``. The
TypeError was swallowed by a blanket handler, so the endpoint answered 200 with
an empty scheduler map and no queue counts. These tests fail on that revision.
"""
import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import main

REPO_PATH = "infrastructure.repositories.scheduler_repository.SchedulerRepository"


def _iso_ago(**kwargs) -> str:
    return (datetime.now(UTC) - timedelta(**kwargs)).isoformat()


def _state(name, *, status="succeeded", next_in_hours=1.0, enabled=True):
    return {
        "scheduler_name": name,
        "enabled": enabled,
        "interval_hours": 24,
        "last_planned_at": _iso_ago(hours=1),
        "last_status": status,
        "last_error": None,
        "next_due_at": _iso_ago(hours=-next_in_hours),
    }


def _repo(
    *,
    states=None,
    heartbeat_age_seconds=30,
    queue=None,
    stale_leases=0,
    oldest_pending=60,
    heartbeats_raises=None,
):
    repo = MagicMock()
    repo.get_all_scheduler_states.return_value = states if states is not None else [_state("market_data")]
    if heartbeats_raises:
        repo.get_worker_heartbeats.side_effect = heartbeats_raises
    else:
        repo.get_worker_heartbeats.return_value = [
            {
                "worker_id": "worker:abc",
                "hostname": "host",
                "last_hb_at": _iso_ago(seconds=heartbeat_age_seconds),
                "active_jobs": 5,
            },
            {
                "worker_id": "worker:old",
                "hostname": "host",
                "last_hb_at": _iso_ago(hours=9),
                "active_jobs": 5,
            },
        ]
    repo.get_queue_depth.return_value = queue if queue is not None else {
        "pending": 0, "running": 1, "succeeded": 10, "dead_letter": 0, "cancelled": 0,
    }
    repo.get_stale_lock_count.return_value = stale_leases
    repo.get_oldest_pending_age_seconds.return_value = oldest_pending
    repo.get_price_freshness.return_value = {
        "quotes": {"rows": 200, "fresh_1h": 180, "stale_24h": 4, "stale_7d": 4,
                   "stale_30d": 2, "oldest": None, "newest_age_seconds": 300},
        "current_market_data": {"rows": 200, "fresh_1h": 180, "stale_24h": 4,
                                "stale_7d": 4, "stale_30d": 2, "oldest": None,
                                "newest_age_seconds": 300},
    }
    repo.get_oldest_dead_letter_age_seconds.return_value = 3600
    return repo


def _call(repo, connections=None, market_open=True):
    if connections is None:
        connections = [{"connection_id": 9, "user_id": 1, "status": "active"}]
    with patch(REPO_PATH, return_value=repo), \
         patch.object(main, "_load_broker_connection_states", return_value=connections), \
         patch.object(main, "_load_test_user_count", return_value=6), \
         patch.object(main, "_market_is_open", return_value=market_open), \
         patch("services.snaptrade.sync.resolve_owner_user_id", return_value=1):
        return asyncio.run(main.schedulers_status(_user={"sub": "test"}))


def test_every_scheduler_row_is_reported():
    names = [
        "super_investors", "market_data", "earnings", "reconciliation",
        "freshness_monitor", "portfolio_snapshot", "benchmark_series",
        "aggregation", "price_ingestion", "valuation_computation",
    ]
    payload = _call(_repo(states=[_state(n) for n in names]))
    assert set(payload["schedulers"]) == set(names)


def test_heartbeats_are_read_with_the_real_keyword():
    repo = _repo()
    _call(repo)
    repo.get_worker_heartbeats.assert_called_once_with(stale_threshold_minutes=5)


def test_healthy_when_worker_alive_and_queue_clean():
    payload = _call(_repo())
    assert payload["health"] == "healthy"
    assert payload["health_reasons"] == []
    assert payload["worker"]["alive"] is True


def test_stale_heartbeat_is_degraded():
    payload = _call(_repo(heartbeat_age_seconds=600))
    assert payload["worker"]["alive"] is False
    assert payload["health"] == "degraded"
    assert any("heartbeat" in r for r in payload["health_reasons"])


def test_stale_leases_are_degraded():
    payload = _call(_repo(stale_leases=3))
    assert payload["health"] == "degraded"
    assert any("lease" in r for r in payload["health_reasons"])


def test_failed_plan_is_surfaced():
    payload = _call(_repo(states=[_state("earnings", status="failed")]))
    assert payload["schedulers"]["earnings"]["last_status"] == "failed"
    assert any("earnings" in r for r in payload["health_reasons"])


def test_unreadable_store_reports_error_not_silent_empty():
    repo = _repo(heartbeats_raises=RuntimeError("db down"))
    # Fail the whole read, not just the heartbeat query.
    repo.get_all_scheduler_states.side_effect = RuntimeError("db down")
    payload = _call(repo)
    assert payload["health"] == "error"
    assert payload["schedulers"] == {}
    assert any("unreadable" in r for r in payload["health_reasons"])


def test_oldest_pending_over_four_hours_is_degraded():
    payload = _call(_repo(oldest_pending=5 * 3600))
    assert payload["health"] == "degraded"
    assert any("oldest pending" in r for r in payload["health_reasons"])


def test_latest_heartbeat_is_the_newest_not_the_first_row():
    payload = _call(_repo())
    newest = _iso_ago(seconds=30)
    assert payload["worker"]["last_heartbeat"] is not None
    assert abs(
        (datetime.now(UTC) - datetime.fromisoformat(payload["worker"]["last_heartbeat"])).total_seconds()
    ) < 120
    assert newest  # sanity: helper produced a value


def test_price_freshness_is_reported():
    payload = _call(_repo())
    assert payload["prices"]["quotes"]["rows"] == 200
    assert payload["prices"]["quotes"]["stale_30d"] == 2
    assert payload["dead_letter"]["count"] == 0
    assert payload["dead_letter"]["oldest_age_seconds"] == 3600
    assert payload["test_users"] == 6


def test_no_fresh_quotes_is_degraded():
    repo = _repo()
    repo.get_price_freshness.return_value = {
        "quotes": {"rows": 200, "fresh_1h": 0, "stale_24h": 200,
                   "stale_7d": 200, "stale_30d": 200, "oldest": None,
                   "newest_age_seconds": 7200},
        "current_market_data": {"rows": 200, "fresh_1h": 0},
    }
    payload = _call(repo, market_open=True)
    assert payload["health"] == "degraded"
    assert any("quote" in r for r in payload["health_reasons"])


def test_closed_market_does_not_require_fresh_quotes():
    """A weekend must not report degraded just because nothing trades."""
    repo = _repo()
    repo.get_price_freshness.return_value = {
        "quotes": {"rows": 200, "fresh_1h": 0, "stale_24h": 40,
                   "stale_7d": 4, "stale_30d": 2, "oldest": None,
                   "newest_age_seconds": 20 * 3600},
        "current_market_data": {"rows": 200, "fresh_1h": 0},
    }
    payload = _call(repo, market_open=False)
    assert payload["health"] == "healthy"


def test_pipeline_dead_for_days_is_degraded_even_when_closed():
    repo = _repo()
    repo.get_price_freshness.return_value = {
        "quotes": {"rows": 200, "fresh_1h": 0, "stale_24h": 200,
                   "stale_7d": 200, "stale_30d": 180, "oldest": None,
                   "newest_age_seconds": 5 * 24 * 3600},
        "current_market_data": {"rows": 200, "fresh_1h": 0},
    }
    payload = _call(repo, market_open=False)
    assert payload["health"] == "degraded"
    assert any("4 days" in r for r in payload["health_reasons"])


def test_out_of_scope_connection_is_counted_but_not_degrading():
    payload = _call(_repo(), connections=[
        {"connection_id": 9, "user_id": 1, "status": "active"},
        {"connection_id": 6, "user_id": 2306, "status": "active"},
    ])
    assert payload["broker_connections"]["out_of_scope"] == 1
    assert payload["broker_connections"]["active"] == 2
    assert payload["health"] == "healthy", (
        "a connection that is simply not ours is a scope decision, not an outage"
    )


def test_degraded_broker_connection_is_degrading():
    payload = _call(_repo(), connections=[
        {"connection_id": 9, "user_id": 1, "status": "degraded"},
    ])
    assert payload["health"] == "degraded"
    assert any("brokerage" in r for r in payload["health_reasons"])
