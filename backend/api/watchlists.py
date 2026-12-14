#/backend/api/watchlists.py
import asyncio
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from application.services.watchlist_service import WatchlistService
from database import supabase
from dependencies import (
    get_current_user_dep,
    get_watchlist_repository,
    get_watchlist_service,
    limiter,
)
from infrastructure.repositories.supabase_repository import (
    SupabaseWatchlistRepository,
)
from shared.exceptions.base import AppException
from shared.time_utils import now_iso

router = APIRouter()
logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────────
MAX_WATCHLISTS_PER_USER  = 5
MAX_STOCKS_PER_WATCHLIST = 50
MAX_NAME_LENGTH          = 50

# -----------------------------------------------------------------------------
# SSE subscription state (BE-08: behind an injectable broker)
# -----------------------------------------------------------------------------
from shared.sse_broker import get_broker, set_broker  # noqa: E402  (seam import)

# Backwards-compatible aliases: existing callers/tests that read these module
# globals still see the live state owned by the default broker.
_broker = get_broker()
user_queues = _broker.user_queues  # type: ignore[attr-defined]
symbol_subscribers = _broker.symbol_subscribers  # type: ignore[attr-defined]


def _safe_put(queue: asyncio.Queue, payload: dict) -> bool:
    """Non-blocking put with drop-oldest backpressure.

    If queue is full, removes the oldest item to make room for the new one.
    This ensures the newest price always reaches the client (latest-wins).
    """
    if queue.full():
        try:
            queue.get_nowait()  # drop oldest
        except asyncio.QueueEmpty:
            pass
    try:
        queue.put_nowait(payload)
        return True
    except asyncio.QueueFull:
        logger.warning("[SSE] Queue full after drop-oldest — dropping event")
        return False





# ── Helper ─────────────────────────────────────────────────────────────────
def _resolve_db_user_id(auth_id: str) -> int:
    """Resolve Firebase auth_id → internal user_id. Raises 403 if not found."""
    res = (
        supabase.table("users")
        .select("user_id")
        .eq("auth_id", auth_id)
        .single()
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=403, detail="User not found.")
    return res.data["user_id"]


def _assert_watchlist_ownership(watchlist_id: int, db_user_id: int) -> dict:
    """
    Fetch watchlist row and verify ownership.
    Returns the row on success. Raises 404 if not found or not owned.
    """
    res = (
        supabase.table("watchlists")
        .select("id, user_id, watchlist_name, is_default")
        .eq("id", watchlist_id)
        .single()
        .execute()
    )
    if not res.data or res.data["user_id"] != db_user_id:
        raise HTTPException(status_code=404, detail="Watchlist not found.")
    return res.data


# ── Request models ──────────────────────────────────────────────────────────
class CreateWatchlistRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=MAX_NAME_LENGTH)

    @field_validator("name")
    @classmethod
    def sanitize_name(cls, v: str) -> str:
        v = " ".join(v.strip().split())
        if not v:
            raise ValueError("Watchlist name cannot be empty.")
        return v


class RenameWatchlistRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=MAX_NAME_LENGTH)

    @field_validator("name")
    @classmethod
    def sanitize_name(cls, v: str) -> str:
        v = " ".join(v.strip().split())
        if not v:
            raise ValueError("Watchlist name cannot be empty.")
        return v


# =============================================================================
# EXISTING ENDPOINTS (UNCHANGED)
# =============================================================================

@router.post("/watchlists/default-with-items", tags=["Watchlists"], status_code=200)
def get_default_watchlist_with_items(
    request: Request,
    service: WatchlistService = Depends(get_watchlist_service),
    user: dict = Depends(get_current_user_dep),
):
    try:
        auth_id = user["sub"]
        return service.get_default_watchlist_with_items(auth_id)
    except AppException as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        logger.exception("get_default_watchlist_with_items failed")
        raise HTTPException(status_code=500, detail="Internal Server Error")


@router.post("/watchlists/default-structure", tags=["Watchlists"], status_code=200)
def get_default_watchlist_structure(
    request: Request,
    service: WatchlistService = Depends(get_watchlist_service),
    user: dict = Depends(get_current_user_dep),
):
    try:
        auth_id = user["sub"]
        return service.get_default_watchlist_structure(auth_id)
    except AppException as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        logger.exception("get_default_watchlist_structure failed")
        raise HTTPException(status_code=500, detail="Internal Server Error")


@router.get("/watchlists/stream", tags=["Watchlists"])
async def stream_watchlist_updates(
    request: Request,
    user: dict = Depends(get_current_user_dep),
):
    auth_id = user["sub"]

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)
        get_broker().add_queue(auth_id, queue)
        try:
            items_res = (
                supabase.table("watchlist_items")
                .select("companies(company_id, ticker_symbol), watchlists(users(auth_id))")
                .eq("watchlists.users.auth_id", auth_id)
                .execute()
            )
            rows = items_res.data or []
            user_symbols = [
                row["companies"]["ticker_symbol"]
                for row in rows
                if row.get("companies")
            ]
            for sym in user_symbols:
                get_broker().subscribe(sym, auth_id)

            # Initial prices are now served via REST (GET /watchlists/:id/prices).
            # SSE stream handles live updates only.

            while True:
                if await request.is_disconnected():
                    break
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=5.0)
                    yield f"data: {json.dumps(data)}\n\n"
                except TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            try:
                get_broker().remove_queue(auth_id, queue)
            except Exception:
                pass

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(event_generator(), media_type="text/event-stream", headers=headers)


@router.get("/stocks/{symbol}/quote", tags=["MarketData"], status_code=200)
def get_stock_quote(
    symbol: str,
    security_id: int | None = None,
    user: dict = Depends(get_current_user_dep),
):
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    sym = (symbol or "").upper().strip()
    if not sym:
        raise HTTPException(status_code=400, detail="Missing symbol")

    # ── Listing-aware path ───────────────────────────────────────────────────
    # A security_id identifies the exact selected listing. Its quote is the
    # listing's own native price; the CDR ratio is applied only when that listing
    # is itself a CDR, and no company-wide exchange_override can contaminate it.
    if security_id is not None:
        sec_res = supabase.table("securities").select("*").eq(
            "security_id", security_id
        ).limit(1).execute()
        sec_rows = sec_res.data or []
        if not sec_rows or str(sec_rows[0].get("symbol", "")).upper() != sym:
            raise HTTPException(status_code=404, detail="Listing not found for symbol")
        security = sec_rows[0]
        qr = supabase.table("quotes").select("*").eq(
            "security_id", security_id
        ).limit(1).execute()
        row = (qr.data or [None])[0]
        identity = {
            "security_id": security["security_id"],
            "symbol": security["symbol"],
            "exchange": security["exchange"],
            "kind": security["kind"],
            "currency": security["currency"],
            "provider_symbol": security["provider_symbol"],
        }
        if not row:
            return {**identity, "price": None, "change": None,
                    "changePercent": None, "lastUpdated": None,
                    "isStale": True, "source": "unavailable"}
        from domain.valuation import price_for_listing
        try:
            effective_price, _ = price_for_listing(security, row.get("current_price"))
            effective_prev, _ = price_for_listing(security, row.get("close_price")) \
                if row.get("close_price") is not None else (None, None)
        except Exception as exc:
            logger.warning("[QUOTE] valuation failed for security %s: %s", security_id, exc)
            effective_price = effective_prev = None
        change = change_percent = None
        if effective_price is not None and effective_prev is not None:
            change = float(effective_price - effective_prev)
            change_percent = (change / float(effective_prev)) * 100 if effective_prev else 0.0
        return {
            **identity,
            "price": float(effective_price) if effective_price is not None else None,
            "change": change,
            "changePercent": change_percent,
            "lastUpdated": row.get("last_updated"),
            "isStale": bool(row.get("is_stale", True)),
            "source": row.get("source", "unknown"),
        }

    # ── Legacy company-keyed path (no security_id supplied) ─────────────────
    c = (
        supabase.table("companies")
        .select("company_id,currency,cdr_ratio")
        .eq("ticker_symbol", sym)
        .limit(1)
        .execute()
    )
    company = c.data[0] if c.data else None
    if not company:
        raise HTTPException(status_code=404, detail=f"Symbol '{sym}' not found")
    company_id = company["company_id"]
    currency   = company.get("currency") or "USD"
    cdr_ratio  = company.get("cdr_ratio")

    # Check if this is a CDR holding (exchange_override = "TOR" in holdings)
    is_cdr = False
    cdr_check_failed = False
    try:
        hold_check = (
            supabase.table("portfolio_holdings")
            .select("exchange_override")
            .eq("company_id", company_id)
            .eq("exchange_override", "TOR")
            .limit(1)
            .execute()
        )
        is_cdr = bool(hold_check.data)
    except Exception as exc:
        cdr_check_failed = True
        logger.warning(
            "CDR holdings lookup failed for company %s (symbol %s): %s",
            company_id, sym, exc, exc_info=True,
        )

    md = (
        supabase.table("current_market_data")
        .select("current_price,close_price,last_updated")
        .eq("company_id", company_id)
        .limit(1)
        .execute()
    )
    row = md.data[0] if md.data else None
    if not row:
        return {"symbol": sym, "currency": currency, "price": None,
                "change": None, "changePercent": None, "lastUpdated": None,
                "isStale": True, "source": "unavailable"}
    def _quote_float(value, field: str):
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError) as exc:
            logger.warning(
                "Non-numeric %s for %s (%r): %s", field, sym, value, exc
            )
            return None

    price       = _quote_float(row.get("current_price"), "current_price")
    prev_close  = _quote_float(row.get("close_price"), "close_price")
    last_updated = row.get("last_updated")

    # Apply CDR adjustment via the single valuation rule (shared.valuation) so
    # this endpoint cannot drift from the snapshot/live paths again.
    # current_market_data is a US (USD) quote source; without an FX rate the
    # kernel returns the ratio-only price, matching this endpoint's contract.
    if is_cdr:
        from shared.valuation import adjust_cdr_price
        if price is not None:
            price = float(
                adjust_cdr_price(
                    price, is_cdr=True, cdr_ratio=cdr_ratio,
                    price_source="current_market_data",
                    layer="api.watchlists.quote",
                ).price
            )
        if prev_close is not None:
            prev_close = float(
                adjust_cdr_price(
                    prev_close, is_cdr=True, cdr_ratio=cdr_ratio,
                    price_source="current_market_data",
                    layer="api.watchlists.quote",
                ).price
            )

    change = change_percent = None
    if price is not None and prev_close is not None:
        change = price - prev_close
        change_percent = (change / prev_close) * 100 if prev_close else 0.0
    return {
        "symbol":        sym,
        "currency":      currency,
        "price":         price,
        "change":        change,
        "changePercent": float(change_percent) if change_percent is not None else None,
        "lastUpdated":   last_updated,
        "isStale":       True if cdr_check_failed else False,
        "source":        "cdr_check_failed" if cdr_check_failed else "current_market_data",
    }


async def broadcast_stock_update(
    symbol: str, price: float, change: float, change_percent: float,
    identity: dict | None = None,
):
    broker = get_broker()
    uids = broker.subscribers_for(symbol)
    if not uids:
        return
    if identity:
        # Listing-aware event: identity is carried explicitly so two listings that
        # share a ticker remain distinguishable. build_quote_event is the contract
        # helper and requires the full identity — it never guesses from the symbol.
        from domain.listing_identity import build_quote_event
        payload = build_quote_event(
            identity=identity,
            price=price,
            last_updated=now_iso(),
            change=change,
            change_percent=change_percent,
            source="live",
        )
        payload["symbol"] = symbol
    else:
        payload = {
            "type":          "price_update",
            "symbol":        symbol,
            "price":         float(price),
            "change":        float(change),
            "changePercent": float(change_percent),
            "lastUpdated":   now_iso(),
            "source":        "live",
        }
    for uid in uids:
        # A shared broker fans the symbol out to every worker; each worker
        # only writes to its own locally-attached queues.
        for queue in broker.queues_for(uid):
            _safe_put(queue, payload)

async def broadcast_valuation_ready(symbol: str, method: str, company_id: int) -> None:
    broker = get_broker()
    uids = broker.subscribers_for(symbol)
    if not uids:
        return
    payload = {
        "type":      "valuation_ready",
        "symbol":    symbol,
        "method":    method,
        "companyId": company_id,
    }
    for uid in uids:
        for queue in broker.queues_for(uid):
            _safe_put(queue, payload)


async def _push_initial_prices(rows: list, queue: asyncio.Queue) -> None:
    """Push one-time price snapshot into the SSE queue.

    Prefers the listing's own quote: a company snapshot cannot distinguish
    META/NMS from META/NEO, and after the price-grain change the company slot
    is the issuer's home listing, not necessarily the watchlist's listing.
    """
    from shared.price_utils import build_price_snapshot

    try:
        if not rows:
            return

        company_ids = list({
            row["companies"]["company_id"]
            for row in rows
            if row.get("companies") and "company_id" in row["companies"]
        })
        if not company_ids:
            return

        snapshots = build_price_snapshot(supabase, company_ids, source="db_cached")

        from infrastructure.repositories.security_repository import SecurityRepository

        security_ids = [row.get("security_id") for row in rows if row.get("security_id")]
        listing_quotes = SecurityRepository().get_quotes(security_ids) if security_ids else {}
        security_meta: dict[int, dict] = {}
        if security_ids:
            sec_rows = (
                supabase.table("securities").select("*")
                .in_("security_id", security_ids).execute()
            ).data or []
            security_meta = {int(r["security_id"]): r for r in sec_rows}

        for row in rows:
            company = row.get("companies") or {}
            cid = company.get("company_id")
            symbol = company.get("ticker_symbol")
            if cid is None or not symbol:
                continue
            sid = row.get("security_id")
            quote = listing_quotes.get(sid) if sid else None
            security = security_meta.get(sid) if sid else None
            if quote and quote.get("current_price") is not None:
                price = float(quote["current_price"])
                prev = quote.get("close_price")
                prev = float(prev) if prev is not None else None
                snap = {
                    "price": price,
                    "prevClose": prev,
                    "change": (price - prev) if prev is not None else None,
                    "changePercent": ((price - prev) / prev * 100) if prev else None,
                    "lastUpdated": quote.get("last_updated"),
                    "isStale": quote.get("is_stale"),
                }
                if security:
                    symbol = security.get("symbol") or symbol
            else:
                snap = snapshots.get(cid)
            if not snap:
                continue

            payload = {
                "type":          "price_update",
                "symbol":        symbol,
                "price":         snap["price"],
                "change":        snap["change"],
                "changePercent": snap["changePercent"],
                "lastUpdated":   snap["lastUpdated"],
                "source":        "cached",
                "isStale":       snap["isStale"],
            }
            _safe_put(queue, payload)
    except Exception as e:
        logger.warning(f"[SSE] Failed to push initial prices: {e}")


# =============================================================================
# SSE Subscription Helpers
# =============================================================================

async def subscribe_symbol(symbol: str, auth_id: str) -> bool:
    """Subscribe user to price updates for a symbol."""
    broker = get_broker()
    broker.subscribe(symbol, auth_id)
    success = auth_id in broker.subscribers_for(symbol)
    logger.info(f"SSE: {symbol} subscribed for {auth_id} (success={success})")
    return success


async def unsubscribe_symbol(symbol: str, auth_id: str) -> bool:
    """Unsubscribe user from price updates. Removes symbol if no subscribers remain."""
    broker = get_broker()
    broker.unsubscribe(symbol, auth_id)
    if symbol not in broker.subscribed_symbols():
        logger.info(f"SSE: {symbol} removed (no subscribers)")
    return True


async def broadcast_with_retry(
    symbol: str,
    price: float,
    change: float,
    change_percent: float,
    max_retries: int = 3,
    identity: dict | None = None,
) -> bool:
    """Broadcast price update with exponential backoff retry."""
    for attempt in range(max_retries):
        try:
            await broadcast_stock_update(symbol, price, change, change_percent, identity=identity)
            return True
        except Exception as e:
            if attempt == max_retries - 1:
                logger.error(f"SSE: broadcast failed after {max_retries} attempts for {symbol}: {e}")
                return False
            await asyncio.sleep(0.1 * (2 ** attempt))
    return False


# =============================================================================
# NEW ENDPOINTS — Multi-Watchlist
# =============================================================================

# ── GET /watchlists ───────────────────────────────────────────────────────
@router.get("/watchlists", tags=["Watchlists"], status_code=200)
@limiter.limit("30/minute")
def list_watchlists(
    request: Request,
    user: dict = Depends(get_current_user_dep),
):
    """
    List all watchlists for the authenticated user.
    Returns lightweight metadata (no stock items) + stock_count per list.
    Ordered: default first, then by created_at ascending.
    """
    try:
        auth_id    = user["sub"]
        db_user_id = _resolve_db_user_id(auth_id)

        res = (
            supabase.table("watchlists")
            .select("id, watchlist_name, is_default, created_at, watchlist_items(count)")
            .eq("user_id", db_user_id)
            .order("is_default", desc=True)
            .order("created_at",  desc=False)
            .execute()
        )

        watchlists = []
        for row in res.data or []:
            count_rows  = row.get("watchlist_items") or []
            stock_count = count_rows[0]["count"] if count_rows else 0
            watchlists.append({
                "watchlist_id": row["id"],
                "name":         row["watchlist_name"],
                "is_default":   row["is_default"],
                "stock_count":  stock_count,
            })

        return {"watchlists": watchlists}

    except HTTPException:
        raise
    except AppException as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        logger.exception("list_watchlists failed")
        raise HTTPException(status_code=500, detail="Internal Server Error")


# ── POST /watchlists ──────────────────────────────────────────────────────
@router.post("/watchlists", tags=["Watchlists"], status_code=201)
@limiter.limit("10/minute")
def create_watchlist(
    request: Request,
    body: CreateWatchlistRequest,
    user: dict = Depends(get_current_user_dep),
):
    """
    Create a new watchlist.

    Constraints enforced here (server-side, not just UI):
    - Max 5 watchlists per user → 409
    - Unique name per user     → 409 (also enforced by DB unique constraint)
    - Name: 1–50 chars, trimmed, whitespace-collapsed
    """
    try:
        auth_id    = user["sub"]
        db_user_id = _resolve_db_user_id(auth_id)

        # Hard cap: count existing watchlists
        count_res = (
            supabase.table("watchlists")
            .select("id", count="exact")
            .eq("user_id", db_user_id)
            .execute()
        )
        if (count_res.count or 0) >= MAX_WATCHLISTS_PER_USER:
            raise HTTPException(
                status_code=409,
                detail=f"Maximum of {MAX_WATCHLISTS_PER_USER} watchlists reached. "
                       "Delete an existing watchlist to create a new one.",
            )

        try:
            ins = (
                supabase.table("watchlists")
                .insert({
                    "user_id":        db_user_id,
                    "watchlist_name": body.name,
                    "is_default":     False,
                })
                .execute()
            )
        except Exception as db_err:
            if "unique_user_watchlist_name" in str(db_err) or "duplicate" in str(db_err).lower():
                raise HTTPException(
                    status_code=409,
                    detail=f"A watchlist named '{body.name}' already exists.",
                )
            raise

        row = ins.data[0] if ins.data else {}
        return {
            "watchlist_id": row.get("id"),
            "name":         row.get("watchlist_name"),
            "is_default":   row.get("is_default", False),
            "stock_count":  0,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("create_watchlist failed")
        raise HTTPException(status_code=500, detail="Internal Server Error")


# ── PATCH /watchlists/{watchlist_id} ─────────────────────────────────────
@router.patch("/watchlists/{watchlist_id}", tags=["Watchlists"], status_code=200)
@limiter.limit("20/minute")
def rename_watchlist(
    request: Request,
    watchlist_id: int,
    body: RenameWatchlistRequest,
    user: dict = Depends(get_current_user_dep),
):
    """
    Rename a watchlist.

    Security: ownership verified before any write.
    Uniqueness: enforced by DB constraint (unique_user_watchlist_name).
    """
    try:
        auth_id    = user["sub"]
        db_user_id = _resolve_db_user_id(auth_id)
        existing   = _assert_watchlist_ownership(watchlist_id, db_user_id)

        try:
            upd = (
                supabase.table("watchlists")
                .update({"watchlist_name": body.name})
                .eq("id", watchlist_id)
                .execute()
            )
        except Exception as db_err:
            if "unique_user_watchlist_name" in str(db_err) or "duplicate" in str(db_err).lower():
                raise HTTPException(
                    status_code=409,
                    detail=f"A watchlist named '{body.name}' already exists.",
                )
            raise

        row = upd.data[0] if upd.data else {}
        return {
            "watchlist_id": row.get("id", watchlist_id),
            "name":         row.get("watchlist_name", body.name),
            "is_default":   row.get("is_default", existing["is_default"]),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("rename_watchlist failed")
        raise HTTPException(status_code=500, detail="Internal Server Error")


# ── DELETE /watchlists/{watchlist_id} ────────────────────────────────────
@router.delete("/watchlists/{watchlist_id}", tags=["Watchlists"], status_code=204)
@limiter.limit("10/minute")
async def delete_watchlist(
    request: Request,
    watchlist_id: int,
    user: dict = Depends(get_current_user_dep),
    repo: SupabaseWatchlistRepository = Depends(get_watchlist_repository),
):
    """
    Delete a watchlist with SSE cleanup.

    Rules:
    - The default watchlist cannot be deleted.
    - Cascade delete removes all watchlist_items.
    - SSE subscriptions for orphaned symbols are cleaned up.
    """
    try:
        auth_id    = user["sub"]
        db_user_id = _resolve_db_user_id(auth_id)
        existing   = _assert_watchlist_ownership(watchlist_id, db_user_id)

        if existing["is_default"]:
            raise HTTPException(
                status_code=400,
                detail="The default watchlist cannot be deleted.",
            )

        # ── 1. Get symbols BEFORE delete (for cleanup) ──────────────────────
        items = repo.get_items_by_watchlist_id(watchlist_id)
        watchlist_symbols = {
            item["companies"]["ticker_symbol"]
            for item in items
            if item.get("companies")
        }

        # ── 2. Delete watchlist (cascade deletes items) ──────────────────────
        supabase.table("watchlists").delete().eq("id", watchlist_id).execute()

        # ── 3. OPTIMIZED: Get remaining symbols in single query ─────────────
        remaining = set(repo.get_user_symbols(db_user_id))
        orphaned = watchlist_symbols - remaining

        # ── 4. Unsubscribe all orphaned symbols ─────────────────────────────
        if orphaned:
            for symbol in orphaned:
                await unsubscribe_symbol(symbol, auth_id)

        return None

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("delete_watchlist failed")
        raise HTTPException(status_code=500, detail="Internal Server Error")


# ── POST /watchlists/{watchlist_id}/structure ─────────────────────────────
@router.post("/watchlists/{watchlist_id}/structure", tags=["Watchlists"], status_code=200)
@limiter.limit("30/minute")
def get_watchlist_structure_by_id(
    request: Request,
    watchlist_id: int,
    user: dict = Depends(get_current_user_dep),
    service: WatchlistService = Depends(get_watchlist_service),
):
    """
    Get structure (symbols + targets, no live prices) for a specific watchlist.
    Mirrors /watchlists/default-structure but for any owned watchlist by ID.

    NOTE: WatchlistService.get_watchlist_structure_by_id(auth_id, watchlist_id)
    must be implemented in application/services/watchlist_service.py,
    mirroring get_default_watchlist_structure() but accepting watchlist_id.
    """
    try:
        auth_id    = user["sub"]
        db_user_id = _resolve_db_user_id(auth_id)
        _assert_watchlist_ownership(watchlist_id, db_user_id)  # security gate

        return service.get_watchlist_structure_by_id(auth_id, watchlist_id)

    except HTTPException:
        raise
    except AppException as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        logger.exception("get_watchlist_structure_by_id failed")
        raise HTTPException(status_code=500, detail="Internal Server Error")


# ── GET /watchlists/{watchlist_id}/prices ─────────────────────────────────
@router.get("/watchlists/{watchlist_id}/prices", tags=["Watchlists"], status_code=200)
@limiter.limit("30/minute")
def get_watchlist_prices(
    request: Request,
    watchlist_id: int,
    page: int = Query(1, ge=1, description="1-based page number"),
    page_size: int = Query(50, ge=1, le=100, description="Items per page"),
    user: dict = Depends(get_current_user_dep),
):
    """Return current prices for all stocks in a watchlist.

    Used by the frontend on initial load instead of relying on the SSE
    initial push. Paginated at 50 stocks per page (default).

    BE-07: `page`/`page_size` are typed, bounded Query parameters so malformed
    input is rejected with 422 by FastAPI instead of a 500 in the handler.
    """
    from shared.price_utils import build_price_snapshot

    try:
        auth_id = user["sub"]
        db_user_id = _resolve_db_user_id(auth_id)
        _assert_watchlist_ownership(watchlist_id, db_user_id)

        items_res = (
            supabase.table("watchlist_items")
            .select("security_id, companies(company_id, ticker_symbol)")
            .eq("watchlist_id", watchlist_id)
            .execute()
        )
        rows = items_res.data or []
        stocks = [
            {
                "company_id": row["companies"]["company_id"],
                "symbol": row["companies"]["ticker_symbol"],
                "security_id": row.get("security_id"),
            }
            for row in rows
            if row.get("companies") and "company_id" in row["companies"]
        ]

        total = len(stocks)
        start = (page - 1) * page_size
        end = min(start + page_size, total)
        page_stocks = stocks[start:end]

        company_ids = [s["company_id"] for s in page_stocks]
        price_snapshot = build_price_snapshot(supabase, company_ids, source="db_cached")

        # Listing-level quotes: the price monitor already applied CDR/FX via the
        # valuation kernel when writing these rows. A symbol/company snapshot
        # cannot distinguish META/NMS from META/NEO, so prefer the security quote.
        from infrastructure.repositories.security_repository import SecurityRepository
        security_ids = [s["security_id"] for s in page_stocks if s.get("security_id")]
        listing_quotes = SecurityRepository().get_quotes(security_ids) if security_ids else {}
        security_meta: dict[int, dict] = {}
        if security_ids:
            sec_rows = (
                supabase.table("securities").select("*")
                .in_("security_id", security_ids).execute()
            ).data or []
            security_meta = {int(r["security_id"]): r for r in sec_rows}

        results = []
        for s in page_stocks:
            cid = s["company_id"]
            sid = s.get("security_id")
            quote = listing_quotes.get(sid) if sid else None
            security = security_meta.get(sid) if sid else None
            valuation_failed = False
            if quote and quote.get("current_price") is not None and security is not None:
                from domain.valuation import price_for_listing
                try:
                    effective, _ = price_for_listing(security, quote["current_price"])
                    prev_raw = quote.get("close_price")
                    prev, _ = price_for_listing(security, prev_raw) if prev_raw is not None else (None, None)
                    change = float(effective - prev) if prev is not None else None
                    change_pct = (change / float(prev)) * 100 if prev else None
                    results.append({
                        "company_id": cid,
                        "securityId": sid,
                        "symbol": s["symbol"],
                        "price": float(effective),
                        "prevClose": float(prev) if prev is not None else None,
                        "change": change,
                        "changePercent": change_pct,
                        "isStale": bool(quote.get("is_stale", True)),
                        "lastUpdated": quote.get("last_updated"),
                        "source": quote.get("source", "listing_quote"),
                    })
                    continue
                except Exception as exc:
                    valuation_failed = True
                    logger.warning(
                        "Listing quote valuation failed for security %s "
                        "(stock %s in watchlist %s): %s",
                        sid, s["symbol"], watchlist_id, exc, exc_info=True,
                    )

            ps = price_snapshot.get(cid, {})
            results.append({
                "company_id": cid,
                "securityId": sid,
                "symbol": s["symbol"],
                "price": ps.get("price"),
                "prevClose": ps.get("prevClose"),
                "change": ps.get("change"),
                "changePercent": ps.get("changePercent"),
                "isStale": True if valuation_failed else ps.get("isStale", True),
                "lastUpdated": ps.get("lastUpdated"),
                "source": "valuation_fallback" if valuation_failed else ps.get("source", "unknown"),
            })

        return {
            "watchlist_id": watchlist_id,
            "prices": results,
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total": total,
                "total_pages": (total + page_size - 1) // page_size,
            },
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("get_watchlist_prices failed")
        raise HTTPException(status_code=500, detail="Internal Server Error")
