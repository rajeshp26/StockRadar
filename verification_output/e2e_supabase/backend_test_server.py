#!/usr/bin/env python3
"""Start the unmodified backend with test-only throttles and provider removed.

E2E exercises functional contracts, not throttling or Yahoo availability.
slowapi decorators are applied at import time, so the test launcher patches
the decorator before importing the application. The price monitor is likewise
pointed at the isolated Supabase quote table instead of the live provider, so a
listing-scoped SSE frame is deterministic (META/NMS and META/NEO stay distinct).
No backend source file is edited and no test is skipped or deleted.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from slowapi import Limiter  # noqa: E402


def _no_limit(self, *args, **kwargs):  # type: ignore[no-untyped-def]
    def decorator(fn):  # type: ignore[no-untyped-def]
        return fn

    return decorator


Limiter.limit = _no_limit  # type: ignore[assignment]

from database import supabase  # noqa: E402
from domain import provider_resilience as resilience  # noqa: E402


def _isolated_refresh_listing(
    provider,  # type: ignore[no-untyped-def]
    security: dict,
    breaker,  # type: ignore[no-untyped-def]
    provider_breaker=None,  # type: ignore[no-untyped-def]
    pacer=None,  # type: ignore[no-untyped-def]
    now=None,  # type: ignore[no-untyped-def]
):
    """Return a quote from the isolated DB; keep the real listing contract."""
    security_id = int(security["security_id"])
    provider_symbol = resilience.normalize_provider_symbol(security["provider_symbol"])
    result = (
        supabase.table("quotes")
        .select("current_price,close_price")
        .eq("security_id", security_id)
        .limit(1)
        .execute()
    )
    row = (result.data or [{}])[0]
    price = row.get("current_price")
    previous = row.get("close_price")
    if price is None:
        return resilience.ListingRefresh(
            security_id=security_id,
            provider_symbol=provider_symbol,
            skipped=True,
            reason="no_price",
        )
    return resilience.ListingRefresh(
        security_id=security_id,
        provider_symbol=provider_symbol,
        price=float(price),
        raw={
            "price": float(price),
            "previous_close": float(previous) if previous is not None else None,
        },
    )


resilience.refresh_listing = _isolated_refresh_listing  # type: ignore[assignment]

from uvicorn.main import main  # noqa: E402

sys.argv = [
    "uvicorn",
    "main:app",
    "--host",
    "127.0.0.1",
    "--port",
    "8101",
    "--log-level",
    "info",
]
main()
