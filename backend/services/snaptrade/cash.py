"""Cash-row construction and FX conversion for broker balances.

Kept free of database access so both the writer (sync) and the reader
(``PortfolioRepository.get_cash_balance``) share one definition of "what cash
rows a sync produces".

Two rules matter and are easy to get wrong:

1. ``balances`` is the cash authority. One row per returned currency.
2. A ``cash_equivalent`` position (money-market fund) is folded into cash **only
   when ``balances`` has no row for that currency**. The vendor's ``balances``
   already includes money-market funds, so summing both double-counts them
   (design §9.3).
"""
from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from services.snaptrade.mapper import MappedPosition, dec

if TYPE_CHECKING:
    from collections.abc import Iterable


def build_cash_rows(
    balances: Iterable[dict[str, Any]], positions: Iterable[MappedPosition]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    balance_currencies: set[str] = set()
    for balance in balances:
        currency = (balance.get("currency") or {}).get("code")
        if not currency:
            continue
        code = str(currency).upper()
        balance_currencies.add(code)
        buying_power = balance.get("buying_power")
        rows.append(
            {
                "currency": code,
                "cash": dec(balance.get("cash")),
                "buying_power": None if buying_power is None else dec(buying_power),
                "source": "balances",
            }
        )

    for position in positions:
        if not position.cash_equivalent:
            continue
        code = (position.currency or "USD").upper()
        if code in balance_currencies:
            # balances already includes it; adding the position double-counts.
            continue
        rows.append(
            {
                "currency": code,
                "cash": position.cash_equivalent_value,
                "buying_power": None,
                "source": "cash_equivalent_position",
            }
        )
    return rows


def sum_cash_rows(
    rows: Iterable[dict[str, Any]],
    account_currency: str | None,
    fx_service: Any | None,
    target_date: Any,
) -> Decimal:
    """Sum cash rows, converting non-account currencies at ``target_date``.

    Mirrors the existing transaction-sum conversion exactly: a missing FX rate
    leaves the amount unconverted rather than dropping it.
    """
    total = Decimal("0.00")
    for row in rows:
        amount = Decimal(str(row.get("cash") or 0))
        currency = str(row.get("currency") or "").upper()
        if (
            account_currency
            and fx_service
            and currency
            and currency != account_currency.upper()
        ):
            rate = fx_service.get_rate(currency, account_currency.upper(), target_date)
            if rate is not None:
                amount = amount * rate
        total += amount
    return total
