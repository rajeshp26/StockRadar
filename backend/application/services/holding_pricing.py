"""Single implementation of holding price, CDR, FX and gain enrichment.

Both the live portfolio routes and ``PortfolioService`` call this module so the
money-relevant sequence has one owner.
"""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import Any

from shared.fx_service import FXService
from shared.snapshot_builder import convert_holding_fx
from shared.time_utils import now_utc
from shared.valuation import adjust_cdr_price

logger = logging.getLogger(__name__)


def load_security_quotes(supabase_client, holdings: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """security_id -> quote (with the listing's currency), for these holdings.

    A quote belongs to a listing, not to an issuer: the CDR's price is the CDR's
    own quote, and the US common's price is its own. Callers pass the result to
    :func:`enrich_holdings_with_prices` so a holding is valued from the listing
    it actually holds.
    """
    ids = {int(h["security_id"]) for h in holdings if h.get("security_id")}
    if not ids:
        return {}
    try:
        quotes = (
            supabase_client.table("quotes")
            .select("security_id,current_price,close_price,last_updated,is_stale,source")
            .in_("security_id", sorted(ids))
            .execute()
        ).data or []
    except Exception as exc:
        logger.warning("Security quote fetch failed (%s securities): %s", len(ids), exc)
        return {}
    try:
        metas = (
            supabase_client.table("securities")
            .select("security_id,currency,kind,exchange")
            .in_("security_id", sorted(ids))
            .execute()
        ).data or []
    except Exception:
        metas = []
    meta = {int(m["security_id"]): m for m in metas}
    out: dict[int, dict[str, Any]] = {}
    for q in quotes:
        sid = int(q["security_id"])
        m = meta.get(sid) or {}
        out[sid] = {
            **q,
            "currency": m.get("currency"),
            "kind": m.get("kind"),
            "exchange": m.get("exchange"),
        }
    return out


def enrich_holdings_with_prices(
    holdings: list[dict[str, Any]],
    prices: dict[int, float],
    cdr_ratios: dict[int, float],
    account_currency_map: dict[int, str],
    *,
    fx_svc: FXService | None = None,
    enable_fx: bool = True,
    as_of: date | None = None,
    default_currency: str = "CAD",
    include_quality_flags: bool = False,
    security_quotes: dict[int, dict[str, Any]] | None = None,
    supabase_client=None,
) -> list[dict[str, Any]]:
    """Apply CDR, FX and gain calculation once for every holding.

    When a holding names a listing (``security_id``) and that listing has a
    quote, the listing's own price and currency are used and the CDR ratio is
    **not** applied: the quote already is the instrument's price. The
    company-level ``prices`` path (with ratio) remains the fallback for holdings
    without a listing.

    The input list is mutated in place and returned for caller convenience.
    """
    if not holdings:
        return holdings

    if security_quotes is None and supabase_client is not None:
        security_quotes = load_security_quotes(supabase_client, holdings)
    security_quotes = security_quotes or {}

    as_of = as_of or now_utc().date()

    for h in holdings:
        cid = h.get("company_id")
        qty = h.get("quantity", 0) or 0
        total_cost = h.get("total_cost", 0) or 0
        avg_cost = h.get("average_cost", 0) or 0

        quote = None
        if h.get("security_id"):
            try:
                quote = security_quotes.get(int(h["security_id"]))
            except (TypeError, ValueError):
                quote = None

        if quote and quote.get("current_price") is not None:
            effective_price = float(quote["current_price"])
            h["price_currency"] = quote.get("currency") or "USD"
            h["price_source"] = quote.get("source") or "quotes"
            h["price_observed_at"] = quote.get("last_updated")
            h["current_price"] = effective_price
            h["current_value"] = effective_price * qty
            if include_quality_flags:
                h["data_quality_flag"] = "STALE" if quote.get("is_stale") else "OK"
            continue

        price = prices.get(cid)
        if price is not None:
            effective_price = float(price)
            override = h.get("exchange_override")
            if isinstance(override, dict):
                raise TypeError(
                    "exchange_override is one holding's value, not a "
                    "company-keyed map; resolving it per company gives one "
                    "account the other account's override"
                )
            if override == "TOR":
                acc_currency = account_currency_map.get(
                    h.get("account_id"), default_currency
                )
                fx_rate = None
                if fx_svc is not None:
                    try:
                        fx_rate = fx_svc.get_rate("USD", acc_currency, as_of)
                    except Exception as exc:
                        logger.warning(
                            "USD->%s FX rate unavailable for CDR company %s: %s",
                            acc_currency, cid, exc,
                        )
                adjusted = adjust_cdr_price(
                    effective_price,
                    is_cdr=True,
                    cdr_ratio=cdr_ratios.get(cid),
                    price_source="current_market_data",
                    account_currency=acc_currency,
                    fx_rate=fx_rate,
                    layer="holding_pricing",
                    company_id=cid,
                )
                effective_price = float(adjusted.price)
                # The CDR price is now in the account's currency; do not
                # convert it a second time below.
                h["price_currency"] = "CAD"
            h["current_price"] = effective_price
            h["current_value"] = effective_price * qty
        else:
            h["current_price"] = float(avg_cost) if avg_cost else 0.0
            h["current_value"] = float(total_cost) if total_cost else 0.0

        if include_quality_flags:
            h["data_quality_flag"] = (
                "COST_FALLBACK" if price is None else "OK"
            )

    if enable_fx:
        for h in holdings:
            acc_currency = account_currency_map.get(
                h.get("account_id"), default_currency
            )
            raw_value = Decimal(str(h.get("current_value") or 0))
            raw_cost = Decimal(str(h.get("total_cost") or 0))
            conv_value, conv_cost = convert_holding_fx(
                h, raw_value, raw_cost, acc_currency, fx_svc, as_of, True,
            )
            h["current_value"] = float(conv_value)
            h["total_cost"] = float(conv_cost)
            h["value_currency"] = acc_currency
    else:
        for h in holdings:
            h["value_currency"] = default_currency

    for h in holdings:
        total_cost = float(h.get("total_cost", 0) or 0)
        h["unrealized_gain_loss"] = h["current_value"] - total_cost
        h["unrealized_gain_loss_pct"] = (
            (h["unrealized_gain_loss"] / total_cost * 100)
            if total_cost > 0 else 0.0
        )

    return holdings
