# backend/services/snaptrade/dividends.py
"""Project SnapTrade dividend events into ``portfolio_dividends``.

The CSV path derives dividends from the frozen ``portfolio_transactions`` table.
Live accounts never write that table, so before this projection their dividends
existed only in ``portfolio_events`` and the overview / Dividends tab showed
zero.

The projection is keyed on the event id, so a re-sync appends only new dividend
events and never duplicates a row. ``portfolio_dividends`` is a derived table:
the event log remains the source of truth.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from database import supabase

logger = logging.getLogger(__name__)

_BATCH_SIZE = 500
PAGE_SIZE = 1000


def _parse_payment_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _is_dividend(data: dict[str, Any]) -> bool:
    activity = str(data.get("activity_type") or "").strip().lower()
    return activity == "dividend"


def project_dividends_for_account(account_id: int) -> int:
    """Upsert every positive dividend event for one account.

    Returns the number of event rows considered (not necessarily inserted:
    already-projected events are skipped by the unique key).
    """
    try:
        # PostgREST caps an unbounded select (1000 rows by default). Account 26
        # already has more than that, so page explicitly or half the dividends
        # are silently invisible.
        page_size = PAGE_SIZE
        offset = 0
        rows: list[dict[str, Any]] = []
        while True:
            chunk = (
                supabase.table("portfolio_events")
                .select("id, data")
                .eq("aggregate_id", f"account_{account_id}")
                .eq("event_type", "transaction_imported")
                .order("id")
                .range(offset, offset + page_size - 1)
                .execute()
            ).data or []
            rows.extend(chunk)
            if len(chunk) < page_size:
                break
            offset += page_size
    except Exception as e:
        logger.warning(
            "dividend projection: event read failed for account %s: %s", account_id, e
        )
        return 0

    payload: list[dict[str, Any]] = []
    for row in rows:
        data = row.get("data") or {}
        if not _is_dividend(data):
            continue
        symbol = str(data.get("symbol") or "").strip()
        payment_date = _parse_payment_date(data.get("transaction_date"))
        try:
            amount = float(data.get("net_cash_amount"))
        except (TypeError, ValueError):
            continue
        if not symbol or payment_date is None or amount <= 0:
            continue
        currency = str(data.get("currency") or "CAD").upper()[:3]
        payload.append(
            {
                "account_id": account_id,
                "company_id": data.get("company_id"),
                "transaction_id": None,
                "event_id": row["id"],
                "symbol": symbol[:20],
                "payment_date": payment_date.isoformat(),
                "amount": round(amount, 8),
                "currency": currency,
                "fiscal_year": payment_date.year,
                "fiscal_month": payment_date.month,
            }
        )

    if not payload:
        return 0

    inserted_or_seen = 0
    try:
        for start in range(0, len(payload), _BATCH_SIZE):
            chunk = payload[start : start + _BATCH_SIZE]
            supabase.table("portfolio_dividends").upsert(
                chunk,
                on_conflict="account_id,event_id",
                ignore_duplicates=True,
            ).execute()
            inserted_or_seen += len(chunk)
    except Exception as e:
        logger.warning(
            "dividend projection: upsert failed for account %s: %s", account_id, e
        )
        return inserted_or_seen

    logger.info(
        "dividend projection: account %s has %s dividend event(s) projected",
        account_id,
        len(payload),
    )
    return len(payload)
