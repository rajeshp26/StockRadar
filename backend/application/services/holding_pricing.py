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
) -> list[dict[str, Any]]:
    """Apply CDR, FX and gain calculation once for every holding.

    The input list is mutated in place and returned for caller convenience.
    """
    if not holdings:
        return holdings

    as_of = as_of or now_utc().date()

    for h in holdings:
        cid = h.get("company_id")
        price = prices.get(cid)
        qty = h.get("quantity", 0) or 0
        total_cost = h.get("total_cost", 0) or 0
        avg_cost = h.get("average_cost", 0) or 0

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
