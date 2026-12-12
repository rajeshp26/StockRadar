"""BE-08: injectable seam for SSE subscription state.

The default broker keeps the original in-process queues and symbol->user map,
so behaviour is unchanged for a single uvicorn worker. A horizontally-scaled
deployment can replace it with a Redis/Postgres pub-sub implementation via
``set_broker`` without changing the endpoint or broadcast call sites.

This module deliberately has no dependency on ``api.watchlists`` or FastAPI so
it can be imported from startup code and tests without cycles.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Protocol, runtime_checkable

__all__ = [
    "SubscriptionBroker",
    "InMemorySubscriptionBroker",
    "get_broker",
    "set_broker",
    "assert_sse_worker_compatible",
]


@runtime_checkable
class SubscriptionBroker(Protocol):
    """Contract a shared pub/sub backend must satisfy.

    Local SSE clients stay attached to the worker that served them; a shared
    implementation fans a published symbol out to every worker, which then
    writes to its own queues via ``queues_for``.
    """

    def add_queue(self, auth_id: str, queue: asyncio.Queue) -> None: ...

    def remove_queue(self, auth_id: str, queue: asyncio.Queue) -> None: ...

    def drop_user(self, auth_id: str) -> None: ...

    def queues_for(self, auth_id: str) -> list[asyncio.Queue]: ...

    def subscribe(self, symbol: str, auth_id: str) -> None: ...

    def unsubscribe(self, symbol: str, auth_id: str) -> None: ...

    def subscribers_for(self, symbol: str) -> set[str]: ...

    def subscribed_symbols(self) -> list[str]: ...


class InMemorySubscriptionBroker:
    """Default single-process broker. No cross-worker fan-out (see BE-08 guard)."""

    def __init__(self) -> None:
        self.user_queues: dict[str, list[asyncio.Queue]] = defaultdict(list)
        self.symbol_subscribers: dict[str, set[str]] = defaultdict(set)

    def reset(self) -> None:
        """Clear all state in place, preserving object identity for aliases."""
        self.user_queues.clear()
        self.symbol_subscribers.clear()

    def add_queue(self, auth_id: str, queue: asyncio.Queue) -> None:
        self.user_queues[auth_id].append(queue)

    def remove_queue(self, auth_id: str, queue: asyncio.Queue) -> None:
        queues = self.user_queues.get(auth_id, [])
        if queue in queues:
            queues.remove(queue)
        if not queues:
            self.user_queues.pop(auth_id, None)
            for sym in list(self.symbol_subscribers.keys()):
                self.symbol_subscribers[sym].discard(auth_id)
                if not self.symbol_subscribers[sym]:
                    self.symbol_subscribers.pop(sym, None)

    def drop_user(self, auth_id: str) -> None:
        """Remove a user entirely (connection cleanup)."""
        self.user_queues.pop(auth_id, None)
        for sym in list(self.symbol_subscribers.keys()):
            self.symbol_subscribers[sym].discard(auth_id)
            if not self.symbol_subscribers[sym]:
                self.symbol_subscribers.pop(sym, None)

    def queues_for(self, auth_id: str) -> list[asyncio.Queue]:
        return list(self.user_queues.get(auth_id, []))

    def subscribe(self, symbol: str, auth_id: str) -> None:
        self.symbol_subscribers[symbol].add(auth_id)

    def unsubscribe(self, symbol: str, auth_id: str) -> None:
        self.symbol_subscribers[symbol].discard(auth_id)
        if symbol in self.symbol_subscribers and not self.symbol_subscribers[symbol]:
            del self.symbol_subscribers[symbol]

    def subscribers_for(self, symbol: str) -> set[str]:
        return set(self.symbol_subscribers.get(symbol, set()))

    def subscribed_symbols(self) -> list[str]:
        return list(self.symbol_subscribers.keys())


_default_broker: SubscriptionBroker = InMemorySubscriptionBroker()


def get_broker() -> SubscriptionBroker:
    return _default_broker


def set_broker(broker: SubscriptionBroker) -> None:
    """Replace the broker (e.g. with a Redis-backed implementation)."""
    global _default_broker
    if not isinstance(broker, SubscriptionBroker):
        raise TypeError(f"{type(broker).__name__} does not satisfy SubscriptionBroker")
    _default_broker = broker


def assert_sse_worker_compatible(
    settings, *, environment: str | None = None, logger=None
) -> None:
    """Fail fast when a deployed multi-worker setup would silently lose SSE.

    The in-process broker is only correct with one worker. Production/staging
    must either run a single worker or explicitly opt in after injecting a
    shared ``SubscriptionBroker``.
    """
    import os

    env = (environment or getattr(settings, "ENVIRONMENT", "development")).lower()
    if env not in {"production", "staging"}:
        return
    if getattr(settings, "SSE_ALLOW_MULTI_WORKER", False):
        if logger is not None:
            logger.warning(
                "BE-08: multi-worker SSE allowed; ensure a shared SubscriptionBroker "
                "was injected with set_broker()."
            )
        return
    try:
        concurrency = int(os.environ.get("WEB_CONCURRENCY", "1") or "1")
    except (TypeError, ValueError):
        concurrency = 1
    if concurrency > 1:
        raise RuntimeError(
            "BE-08: SSE subscription state is process-local. Refusing to start "
            f"with WEB_CONCURRENCY={concurrency} in {env} unless "
            "SSE_ALLOW_MULTI_WORKER=true and a shared SubscriptionBroker is "
            "injected via set_broker()."
        )
