import asyncio
import logging
import random
import time
from typing import Any

from config import settings
from infrastructure.repositories.price_repository import PriceRepository
from infrastructure.repositories.security_repository import SecurityRepository
from providers.yfinance_provider import YFinanceProvider
from shared.constants import get_effective_skipped_symbols
from shared.time_utils import now_utc

logger = logging.getLogger("stockerpro.price.ingestion")

stock_provider = YFinanceProvider()
repo = PriceRepository()


def timed(logger=logger):
    def decorator(func):
        async def wrapper(*args, **kwargs):
            start = time.time()
            result = await func(*args, **kwargs)
            elapsed = time.time() - start
            logger.info("%s took %.2fs", func.__name__, elapsed)
            return result
        return wrapper
    return decorator


@timed()
async def refresh_all_prices():
    symbols = repo.get_all_active_symbols()

    # Drop delisted/renamed symbols (WBA, CMA, NYCB, CS, ...) before hitting
    # the provider — they 404 on yfinance every cycle and only add retry noise.
    skipped = get_effective_skipped_symbols()
    symbols = [
        s for s in symbols
        if (s.get("symbol") or "").upper() not in skipped
    ]

    company_ids = {s["company_id"] for s in symbols if s.get("company_id")}
    if not company_ids:
        logger.info("[PRICE-INGEST] no active symbols, skipping")
        return

    yfinance_items_by_exchange: dict[str, list] = {}

    for s in symbols:
        cid = s.get("company_id")
        exchange = s.get("exchange_override") or "UNKNOWN"
        provider_symbol = s.get("provider_symbol") or s["symbol"]
        if exchange not in yfinance_items_by_exchange:
            yfinance_items_by_exchange[exchange] = []
        yfinance_items_by_exchange[exchange].append((cid, provider_symbol, exchange, s))

    # provider_symbol -> every entry that names it. The same listing may be
    # held under two company rows and two listings may share a company.
    by_provider: dict[str, list[tuple[int, dict]]] = {}
    for s in symbols:
        prov = s.get("provider_symbol") or s["symbol"]
        by_provider.setdefault(prov, []).append((s["company_id"], s))
    fetched: dict[str, dict] = {}

    if yfinance_items_by_exchange:
        for exchange, items in yfinance_items_by_exchange.items():
            syms = list(set(item[1] for item in items))

            # provider_symbol is already fully qualified (AAPL.NE, AQN.TO), so
            # the provider must not append a venue suffix again. Passing the
            # exchange here is what turned ENB-TO into ENB-TO.TO.
            yf_results = await _fetch_yfinance_batch(
                syms, None,
                per_symbol_timeout=getattr(settings, "YFINANCE_SINGLE_TIMEOUT_SECONDS", 10),
                max_concurrent=2,
            )

            for sym, result in yf_results.items():
                if result["error"]:
                    logger.warning(
                        "[PRICE-INGEST] symbol=%s exchange=%s error=%s",
                        sym, exchange, result["error"],
                    )
                    continue
                if result.get("price") is None:
                    continue
                fetched[sym] = result

    # 1) Listing-level quotes, keyed by security_id. This is the authoritative
    #    store: a CDR's quote belongs to the CDR listing, never to its issuer.
    quotes_written = 0
    has_security_entries = any(
        entry.get("security_id")
        for entries in by_provider.values()
        for _cid, entry in entries
    )
    if fetched and has_security_entries:
        security_repo = SecurityRepository()
        for prov, result in fetched.items():
            for _cid, entry in by_provider.get(prov, []):
                security_id = entry.get("security_id")
                if not security_id:
                    continue
                try:
                    security_repo.upsert_quote(int(security_id), {
                        "current_price": result["price"],
                        "open_price": result.get("open"),
                        "high_price": result.get("high"),
                        "low_price": result.get("low"),
                        "close_price": result.get("close"),
                        "volume": result.get("volume"),
                        "market_state": result.get("market_state"),
                        "source": "yfinance",
                        "is_stale": False,
                    })
                    quotes_written += 1
                except Exception as exc:
                    logger.warning(
                        "[PRICE-INGEST] quote write failed for security %s (%s): %s",
                        security_id, prov, exc,
                    )

    # 2) Legacy company slot = the company's primary (home) listing, so a
    #    company-level reader never sees a CDR quote overwritten by a US one.
    primary = _primary_listing_by_company(symbols)
    company_writes = 0
    for cid, entry in primary.items():
        result = fetched.get(entry.get("provider_symbol") or "")
        if not result:
            continue
        try:
            repo.upsert_price_source(
                company_id=cid,
                exchange=entry.get("exchange_override") or "UNKNOWN",
                price=result["price"],
                source="yfinance",
                currency=entry.get("listing_currency") or "USD",
                ttl_seconds=300,
                details={
                    "open_price": result.get("open"),
                    "high_price": result.get("high"),
                    "low_price": result.get("low"),
                    "close_price": result.get("close"),
                    "volume": result.get("volume"),
                    "market_state": result.get("market_state"),
                },
            )
            company_writes += 1
        except Exception as exc:
            logger.warning("[PRICE-INGEST] company price write failed for %s: %s", cid, exc)

    logger.info(
        "[PRICE-INGEST] refreshed %d quotes, %d company prices across %d exchanges",
        quotes_written, company_writes, len(yfinance_items_by_exchange),
    )

    # Auto-update CDR ratios after price refresh
    await _update_cdr_ratios()

    # Emit split events for unprocessed splits
    _emit_split_events()


def _primary_listing_by_company(symbols: list[dict]) -> dict[int, dict]:
    """Pick one entry per company for the legacy company-level slot.

    A company that has a home (non-CDR) listing uses it; only a pure CDR company
    falls back to its CDR entry. Without this rule two listings for one issuer
    write the same company row and the last write wins nondeterministically.
    """
    primary: dict[int, tuple[tuple[int, int], dict]] = {}
    for entry in symbols:
        cid = entry.get("company_id")
        if not cid:
            continue
        is_cdr = (entry.get("listing_kind") or "").upper() == "CDR"
        is_us = (entry.get("listing_exchange") or "").upper() in (
            "NMS", "NYQ", "ASE", "PCX", "BTS", "PNK", "OID",
        )
        score = (0 if is_cdr else 1, 1 if is_us else 0)
        current = primary.get(cid)
        if current is None or score > current[0]:
            primary[cid] = (score, entry)
    return {cid: entry for cid, (_score, entry) in primary.items()}


async def _update_cdr_ratios():
    """Maintain the structural CDR ratio for CDR companies after price refresh.

    The CDR ratio is a fixed structural property of the instrument (1 CDR =
    1/CDR_RATIO of an underlying US share), fixed by the depositary at issuance.
    It is NOT a market measurement and is NEVER derived from TSX price, CDR
    average cost, or any other price/cost data. This function writes ONLY the
    structural constant ``shared.cdr_utils.CDR_RATIO``. A market-derived value
    written here is a bug.

    A company is CDR when EVERY one of its holdings rows carries
    exchange_override="TOR" (unanimous rule), **scoped to the configured
    owner's accounts**. Per-account CDR classification is owned by
    shared.cdr_utils.derive_cdr_companies_by_account; this function only
    maintains the company-level reference value, which per-account pricing
    (snapshot_builder) applies via each holding's exchange_override.

    The scope matters: test/e2e users share these tables, and a sandbox holding
    with an unset override suppressed the CDR flag for the real owner (measured
    on MSFT). With no owner configured the scan falls back to global.
    """
    from shared.cdr_utils import CDR_RATIO, EXCHANGE_OVERRIDE_TOR
    from shared.owner_scope import owner_account_ids

    scope = owner_account_ids(repo.client)
    hold_query = repo.client.table("portfolio_holdings").select(
        "company_id, exchange_override"
    )
    if scope:
        hold_query = hold_query.in_("account_id", scope)
    hold_result = hold_query.execute()
    total_by_cid: dict[int, int] = {}
    tor_by_cid: dict[int, int] = {}
    for row in (hold_result.data or []):
        cid = int(row["company_id"])
        total_by_cid[cid] = total_by_cid.get(cid, 0) + 1
        if row.get("exchange_override") == EXCHANGE_OVERRIDE_TOR:
            tor_by_cid[cid] = tor_by_cid.get(cid, 0) + 1

    cdr_cids = {
        cid for cid, total in total_by_cid.items()
        if tor_by_cid.get(cid, 0) == total
    }
    if not cdr_cids:
        return

    # BE-16: use the project's UTC clock so the audio/trading date cannot drift
    # by a day on hosts in a non-UTC timezone near midnight.
    today = now_utc().date().isoformat()
    updated = 0
    for cid in cdr_cids:
        try:
            repo.client.table("companies").update(
                {
                    "cdr_ratio": float(CDR_RATIO),
                    "cdr_ratio_date": today,
                    # Required by the companies_cdr_ratio_range CHECK; not read back here
                    "cdr_ratio_source": "structural_constant",
                }
            ).eq("company_id", cid).execute()
            updated += 1
        except Exception as e:
            logger.warning("[CDR-RATIO] failed to update company %d: %s", cid, e)

    logger.info(
        "[CDR-RATIO] wrote structural ratio %s for %d/%d CDR companies",
        CDR_RATIO, updated, len(cdr_cids),
    )


def _emit_split_events() -> None:
    """Emit split events for every (split, account) pair that lacks one.

    Delegates to shared.split_sync.reconcile_split_events: the account set is
    derived from the immutable event stream (holding evidence), never from
    current portfolio_holdings, so accounts that sold the split security before
    the job ran are still covered. The splits.processed latch is updated by the
    reconciler only after a successful emission and is a hint, not a gate —
    reconciliation re-scans ALL splits regardless of latch state.
    """
    from shared.split_sync import reconcile_split_events

    try:
        report = reconcile_split_events(client=repo.client, dry_run=False)
    except Exception as e:
        logger.error("[SPLIT-EVENT] reconciliation failed: %s", e)
        return

    if report.error:
        logger.error("[SPLIT-EVENT] reconciliation error: %s", report.error)
        return

    if report.emitted_events:
        logger.info(
            "[SPLIT-EVENT] emitted %d split events for %d companies",
            report.emitted_events,
            len(report.companies_with_gaps),
        )
    else:
        logger.info(
            "[SPLIT-EVENT] no missing split events (checked %d account-company pairs)",
            report.checked_splits,
        )


async def _fetch_yfinance_batch(
    symbols: list[str], exchange: str,
    per_symbol_timeout: int = 10, max_concurrent: int = 2,
    max_retries: int = 2,
) -> dict[str, dict]:
    sem = asyncio.Semaphore(max_concurrent)

    def _backoff_delay(attempt: int) -> float:
        """Jittered exponential backoff: base 2.5s * 2^(attempt-1), jitter x0.75-1.25.

        Slows the instantaneous request rate to keep yfinance under its 429
        threshold; jitter prevents synchronized thundering-herd retries."""
        delay = 2.5 * (2 ** (attempt - 1))
        return delay * random.uniform(0.75, 1.25)

    def _blank(error: str | None) -> dict:
        return {
            "price": None, "open": None, "high": None, "low": None,
            "close": None, "volume": None, "market_state": None, "error": error,
        }

    async def fetch_one(sym: str) -> tuple:
        for attempt in range(1, max_retries + 2):
            async with sem:
                try:
                    sd = await asyncio.wait_for(
                        asyncio.to_thread(
                            stock_provider.get_stock_details, sym, exchange=exchange,
                        ),
                        timeout=per_symbol_timeout,
                    )
                    if not sd:
                        return sym, _blank("no data")
                    return sym, {
                        "price": sd.price,
                        "open": getattr(sd, "open_price", None),
                        "high": getattr(sd, "high_price", None),
                        "low": getattr(sd, "low_price", None),
                        "close": getattr(sd, "close_price", None),
                        "volume": getattr(sd, "volume", None),
                        "market_state": getattr(sd, "market_state", None),
                        "error": None,
                    }
                except TimeoutError:
                    if attempt <= max_retries:
                        await asyncio.sleep(_backoff_delay(attempt))
                    else:
                        return sym, _blank("timeout")
                except Exception as e:
                    if attempt <= max_retries:
                        await asyncio.sleep(_backoff_delay(attempt))
                    else:
                        return sym, _blank(str(e))
        return sym, _blank("max retries exceeded")

    results = await asyncio.gather(
        *[fetch_one(s) for s in symbols], return_exceptions=True
    )
    return {sym: data for sym, data in results if not isinstance(data, Exception)}


async def handle_price_ingestion(job: dict[str, Any]) -> dict[str, Any]:
    """Handler registered with JobEngine."""
    await refresh_all_prices()
    return {"status": "completed"}
