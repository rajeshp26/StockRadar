"""BE-05 regression: synchronous provider calls must not block the event loop.

Every provider/repository call identified in the audit is wrapped in
``asyncio.to_thread``. These tests prove the offload by asserting the call runs
in a non-main thread, and — for the slow path — that the event loop keeps
making progress while the provider is busy.
"""

from __future__ import annotations

import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
from starlette.requests import Request

import api.stocks as stocks
import main


def _request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 1234),
            "server": ("testserver", 80),
            "scheme": "http",
        }
    )


@pytest.mark.asyncio
async def test_fallback_price_history_runs_fetch_in_worker_thread(monkeypatch):
    seen: dict[str, threading.Thread] = {}

    def fake_fetch(symbol, days):
        seen["thread"] = threading.current_thread()
        return stocks.PriceHistoryResponse(success=True, symbol=symbol, days=days, data=[])

    monkeypatch.setattr(stocks, "_fetch_price_history_yfinance", fake_fetch)
    result = await stocks._fallback_price_history("AAPL", 30)

    assert result.success is True
    assert seen["thread"] is not threading.main_thread()


@pytest.mark.asyncio
async def test_slow_price_provider_does_not_block_event_loop(monkeypatch):
    """While the provider sleeps, an asyncio heartbeat must keep ticking."""
    def slow_fetch(symbol, days):
        time.sleep(0.12)  # simulate a slow network-bound provider
        return stocks.PriceHistoryResponse(success=True, symbol=symbol, days=days, data=[])

    monkeypatch.setattr(stocks, "_fetch_price_history_yfinance", slow_fetch)

    ticks = 0
    done = False

    async def heartbeat():
        nonlocal ticks
        while not done:
            ticks += 1
            await asyncio.sleep(0.005)

    hb = asyncio.create_task(heartbeat())
    try:
        await stocks._fallback_price_history("AAPL", 30)
    finally:
        done = True
        await hb

    # ~24 ticks expected over 120ms; a blocking inline call would yield ~0.
    assert ticks > 5, f"event loop appears blocked (heartbeat ticks={ticks})"


@pytest.mark.asyncio
async def test_stock_news_offloads_both_providers(monkeypatch):
    threads: list[threading.Thread] = []

    def primary(symbol, limit):
        threads.append(threading.current_thread())
        return None  # force the fallback path

    def fallback(symbol, limit):
        threads.append(threading.current_thread())
        return [
            stocks.NewsArticle(title="t", publisher="p", published_at="d")
        ]

    monkeypatch.setattr(stocks, "_get_news_from_defeatbeta", primary)
    monkeypatch.setattr(stocks, "_get_news_from_yfinance", fallback)

    # Call the unwrapped coroutine so slowapi's limiter wrapper is bypassed.
    handler = stocks.get_stock_news.__wrapped__
    response = await handler(_request(), "AAPL", 10, {"sub": "user-1"})

    assert response.success is True
    assert response.source == "yfinance"
    assert len(threads) == 2
    assert all(t is not threading.main_thread() for t in threads)


@pytest.mark.asyncio
async def test_resolve_active_securities_offloads_catalog_lookup():
    seen: dict[str, threading.Thread] = {}

    class FakeCatalog:
        def list_securities_for_symbol(self, symbol):
            seen["thread"] = threading.current_thread()
            return [{"security_id": 1, "provider_symbol": symbol}]

    result = await main._resolve_active_securities(FakeCatalog(), ["AAPL", "MSFT"])

    assert len(result) == 2
    assert seen["thread"] is not threading.main_thread()


@pytest.mark.asyncio
async def test_refresh_listing_offloop_runs_in_worker():
    seen: dict[str, threading.Thread] = {}

    def fake_refresh(adapter, security, breaker, *, provider_breaker, pacer):
        seen["thread"] = threading.current_thread()
        return SimpleNamespace(skipped=False, price=123.45)

    result = await main._refresh_listing_offloop(
        fake_refresh, object(), {"security_id": 1}, object(),
        provider_breaker=object(), pacer=object(),
    )

    assert result.price == 123.45
    assert seen["thread"] is not threading.main_thread()
