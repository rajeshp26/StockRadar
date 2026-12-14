"""Shared price snapshot utilities. Single source of truth for CDR logic and price resolution."""
from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from shared.valuation import adjust_cdr_price

STALE_THRESHOLD_MIN = 5


def get_cdr_maps_for_companies(
    supabase_client,
    company_ids: Iterable[int],
    account_ids: Iterable[int] | None = None,
) -> tuple[dict[int, float], set]:
    """CDR ratios and CDR-classified companies, scoped to one owner's accounts.

    Classification must not depend on who else holds the company in the same
    database: test/e2e users share these tables. When ``account_ids`` is not
    given, the configured Personal owner's accounts are used; an empty scope
    falls back to the previous global scan (no owner configured).
    """
    ids = list({int(c) for c in company_ids})
    if not ids:
        return {}, set()

    if account_ids is None:
        from shared.owner_scope import owner_account_ids

        account_ids = owner_account_ids(supabase_client)
    scope = [int(a) for a in account_ids] if account_ids else []

    comp = (
        supabase_client.table("companies")
        .select("company_id, cdr_ratio")
        .in_("company_id", ids)
        .execute()
    )
    ratios: dict[int, float] = {}
    for r in comp.data or []:
        if r.get("cdr_ratio") is not None:
            ratios[r["company_id"]] = float(r["cdr_ratio"])

    if not ratios:
        return {}, set()

    hold_query = (
        supabase_client.table("portfolio_holdings")
        .select("company_id, exchange_override")
        .in_("company_id", list(ratios.keys()))
    )
    if scope:
        hold_query = hold_query.in_("account_id", scope)
    rows = hold_query.execute().data or []
    total_by_cid: dict[int, int] = {}
    tor_by_cid: dict[int, int] = {}
    for r in rows:
        cid = int(r["company_id"])
        total_by_cid[cid] = total_by_cid.get(cid, 0) + 1
        if r.get("exchange_override") == "TOR":
            tor_by_cid[cid] = tor_by_cid.get(cid, 0) + 1
    # Unanimous rule: a company is company-global TOR only when ALL its
    # holdings rows are TOR. A mixed company (CDR in one account, direct in
    # another - e.g. AAPL) must not be divided here; per-account pricing in
    # snapshot_builder handles those with the account-scoped override.
    tor_cids: set = {
        cid for cid, total in total_by_cid.items()
        if tor_by_cid.get(cid, 0) == total
    }
    return ratios, tor_cids


def apply_cdr_adjustment(
    price: float,
    prev_close: float | None,
    company_id: int,
    cdr_ratios: dict[int, float],
    tor_cids: set,
    default_cdr: float = 10.0,
) -> tuple[float, float | None]:
    if company_id not in tor_cids:
        return price, prev_close
    ratio = cdr_ratios.get(company_id, default_cdr)
    if not ratio or ratio <= 0:
        return price, prev_close
    adjusted = adjust_cdr_price(
        price, is_cdr=True, cdr_ratio=ratio,
        price_source="price_utils", layer="price_utils", company_id=company_id,
    )
    new_prev = None
    if prev_close is not None:
        new_prev = float(
            adjust_cdr_price(
                prev_close, is_cdr=True, cdr_ratio=ratio,
                price_source="price_utils", layer="price_utils", company_id=company_id,
            ).price
        )
    return float(adjusted.price), new_prev


def _is_price_fresh(last_updated: Any) -> bool:
    if last_updated is None:
        return False
    try:
        dt = datetime.fromisoformat(str(last_updated))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        age_min = (datetime.now(UTC) - dt).total_seconds() / 60
        return age_min <= STALE_THRESHOLD_MIN
    except (ValueError, TypeError):
        return False


def build_price_snapshot(
    supabase_client,
    company_ids: list[int],
    source: str = "db_cached",
    account_ids: Iterable[int] | None = None,
) -> dict[int, dict[str, Any]]:
    if not company_ids:
        return {}

    md_res = (
        supabase_client.table("current_market_data")
        .select("company_id, current_price, close_price, last_updated")
        .in_("company_id", company_ids)
        .execute()
    )
    md_map = {r["company_id"]: r for r in (md_res.data or [])}

    cdr_ratios, tor_cids = get_cdr_maps_for_companies(
        supabase_client, company_ids, account_ids
    )

    result: dict[int, dict[str, Any]] = {}

    for cid in company_ids:
        md = md_map.get(cid)
        if not md or md.get("current_price") is None:
            continue

        is_stale = not _is_price_fresh(md.get("last_updated"))

        price, prev_close = apply_cdr_adjustment(
            float(md["current_price"]),
            md.get("close_price"),
            cid, cdr_ratios, tor_cids,
        )

        change = 0.0
        change_pct = 0.0
        if prev_close is not None and prev_close != 0:
            change = price - prev_close
            change_pct = (change / prev_close) * 100

        result[cid] = {
            "price": round(price, 4),
            "prevClose": round(prev_close, 4) if prev_close else None,
            "change": round(change, 4),
            "changePercent": round(change_pct, 4),
            "source": source,
            "lastUpdated": str(md.get("last_updated", "")),
            "isStale": is_stale,
        }

    return result
