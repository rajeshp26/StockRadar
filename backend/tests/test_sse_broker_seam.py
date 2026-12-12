"""BE-08 regression: SSE state is injectable and multi-worker is fail-fast.

The default in-process broker preserves the original behaviour. A shared
pub/sub implementation can be swapped in via ``set_broker`` without touching
the endpoint or broadcast call sites, and deployed multi-worker setups are
refused rather than silently dropping events.
"""

from __future__ import annotations

import asyncio
import os
from unittest.mock import patch

import pytest

from api.watchlists import broadcast_stock_update, subscribe_symbol, unsubscribe_symbol
from shared.sse_broker import (
    InMemorySubscriptionBroker,
    assert_sse_worker_compatible,
    get_broker,
    set_broker,
)


@pytest.fixture
def restore_broker():
    original = get_broker()
    try:
        yield
    finally:
        set_broker(original)


class _Settings:
    def __init__(self, environment: str, allow_multi: bool = False):
        self.ENVIRONMENT = environment
        self.SSE_ALLOW_MULTI_WORKER = allow_multi


# ── Broker seam ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_injected_broker_receives_subscriptions_and_fanout(restore_broker):
    broker = InMemorySubscriptionBroker()
    set_broker(broker)

    assert get_broker() is broker

    queue: asyncio.Queue = asyncio.Queue(maxsize=10)
    await subscribe_symbol("AAPL", "user-1")
    broker.add_queue("user-1", queue)

    await broadcast_stock_update("AAPL", 100.0, 1.5, 1.52)

    event = queue.get_nowait()
    assert event["type"] == "price_update"
    assert event["symbol"] == "AAPL"


@pytest.mark.asyncio
async def test_injected_broker_unsubscribe_is_visible_through_seam(restore_broker):
    broker = InMemorySubscriptionBroker()
    set_broker(broker)

    await subscribe_symbol("MSFT", "user-1")
    await unsubscribe_symbol("MSFT", "user-1")

    assert broker.subscribers_for("MSFT") == set()
    assert "MSFT" not in broker.subscribed_symbols()


def test_set_broker_rejects_non_conforming_object(restore_broker):
    with pytest.raises(TypeError, match="SubscriptionBroker"):
        set_broker(object())


def test_default_broker_owns_queue_and_subscriber_state(restore_broker):
    broker = InMemorySubscriptionBroker()
    queue: asyncio.Queue = asyncio.Queue(maxsize=1)
    broker.add_queue("u", queue)
    broker.subscribe("AAPL", "u")

    assert broker.queues_for("u") == [queue]
    assert broker.subscribers_for("AAPL") == {"u"}

    broker.remove_queue("u", queue)
    assert broker.queues_for("u") == []
    assert broker.subscribers_for("AAPL") == set()


# ── Multi-worker guard ─────────────────────────────────────────────────────

def test_production_multi_worker_is_refused():
    with patch.dict(os.environ, {"WEB_CONCURRENCY": "3"}):
        with pytest.raises(RuntimeError, match="WEB_CONCURRENCY=3"):
            assert_sse_worker_compatible(_Settings("production"))


def test_staging_multi_worker_is_refused():
    with patch.dict(os.environ, {"WEB_CONCURRENCY": "2"}):
        with pytest.raises(RuntimeError, match="process-local"):
            assert_sse_worker_compatible(_Settings("staging"))


def test_production_single_worker_is_allowed():
    with patch.dict(os.environ, {"WEB_CONCURRENCY": "1"}):
        assert_sse_worker_compatible(_Settings("production"))


def test_explicit_multi_worker_opt_in_is_allowed():
    with patch.dict(os.environ, {"WEB_CONCURRENCY": "4"}):
        assert_sse_worker_compatible(_Settings("production", allow_multi=True))


def test_development_multi_worker_is_allowed():
    with patch.dict(os.environ, {"WEB_CONCURRENCY": "8"}):
        assert_sse_worker_compatible(_Settings("development"))
