"""Merge broker-authoritative positions with replay-derived holdings.

The read model (``portfolio_holdings``) stays the single holdings table
(design §8). For a broker-authoritative account the merge is:

    quantity / average cost / total cost   <- broker position
    realized gain/loss                     <- replay (broker has no equivalent)
    currency                               <- broker row, else account currency
    first purchase / last transaction date <- broker as-of, else replay / today

The broker is also the authority on **what is a holding**. A position the batch
marks ``skip_reason`` (crypto, option, short, zero units, cash-equivalent fund) is
not projected even when replay derived one: a crypto ``BUY`` still creates a
replay holding, and without this exclusion the replay row would leak an
instrument §8.5 says ``portfolio_holdings`` cannot represent. Excluding the
symbol — not just the position row — is what keeps the read model and the
position table consistent.

Non-SnapTrade accounts never reach this module: the projection handler's guard
returns ``False`` and the byte-identical replay path runs instead.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from database import supabase

logger = logging.getLogger(__name__)


def _dec(value: Any) -> Decimal:
    return Decimal(str(value)) if value not in (None, "") else Decimal("0")


def broker_positions_are_authoritative(account_id: int) -> bool:
    """One query per rebuild at most (design §8.3)."""
    try:
        res = (
            supabase.table("portfolio_broker_accounts")
            .select("position_authority")
            .eq("account_id", account_id)
            .limit(1)
            .execute()
        )
    except Exception as exc:  # unreadable mapping must not flip an account to broker truth
        logger.warning("Authority read failed for account %s: %s", account_id, exc)
        return False
    return bool(res.data and res.data[0].get("position_authority"))


def _latest_position_batch(
    account_id: int, sync_run_id: int | None = None
) -> tuple[str | None, list[dict[str, Any]]]:
    """The position batch this rebuild must read.

    When the caller *is* the sync run that just wrote the batch, it names the run
    directly: that run is still ``running`` (it is marked ``completed`` only after
    the rebuild), so the reader rule below would otherwise skip it and the merge
    would silently read the previous batch — or nothing on a first sync.

    Otherwise (the projection poll) the newest *completed or partial* batch is
    used: a half-written run is never read, because only a finished run has a
    self-consistent set of position rows (design §6.3).
    """
    mapping = (
        supabase.table("portfolio_broker_accounts")
        .select("broker_account_id")
        .eq("account_id", account_id)
        .limit(1)
        .execute()
    )
    if not mapping.data:
        return None, []
    broker_account_id = mapping.data[0]["broker_account_id"]

    if sync_run_id is not None:
        runs = (
            supabase.table("portfolio_sync_runs")
            .select("sync_run_id, completed_at, started_at")
            .eq("sync_run_id", sync_run_id)
            .limit(1)
            .execute()
        )
    else:
        runs = (
            supabase.table("portfolio_sync_runs")
            .select("sync_run_id, completed_at, started_at")
            .eq("broker_account_id", broker_account_id)
            .in_("status", ["completed", "partial"])
            .order("started_at", desc=True)
            .limit(1)
            .execute()
        )
    if not runs.data:
        return None, []
    run = runs.data[0]
    positions = (
        supabase.table("portfolio_broker_positions")
        .select(
            "symbol, units, cost_basis, currency, opening_date, "
            "cash_equivalent, skip_reason, as_of"
        )
        .eq("sync_run_id", run["sync_run_id"])
        .execute()
    )
    return run.get("completed_at") or run.get("started_at"), positions.data or []


def _company_ids_for(symbols: set[str]) -> dict[str, int]:
    if not symbols:
        return {}
    res = (
        supabase.table("companies")
        .select("ticker_symbol, company_id")
        .in_("ticker_symbol", sorted(symbols))
        .execute()
    )
    return {row["ticker_symbol"]: int(row["company_id"]) for row in res.data or []}


def _account_currency(account_id: int) -> str | None:
    """The account's reporting currency, used only when no row-level
    currency is available. SnapTrade accounts are created with the broker's
    currency, so this is the brokerage's own answer rather than a guess."""
    res = (
        supabase.table("portfolio_accounts")
        .select("currency")
        .eq("account_id", account_id)
        .limit(1)
        .execute()
    )
    rows = res.data or []
    if not rows:
        return None
    value = rows[0].get("currency")
    return str(value).upper() if value else None


def build_holdings_rows(
    account_id: int,
    state: Any,
    overrides: dict[int, str | None],
    sync_run_id: int | None = None,
) -> list[dict[str, Any]]:
    """Produce ``portfolio_holdings`` rows from replay state + broker positions."""
    as_of, broker_rows = _latest_position_batch(account_id, sync_run_id)

    held_symbols = {
        row["symbol"]
        for row in broker_rows
        if row.get("symbol") and not row.get("skip_reason")
    }
    # A symbol the broker reported as *not* a holding must not be re-created by
    # replay (§8.5): crypto/option/short/cash-equivalent instruments have no
    # representation in ``portfolio_holdings``.
    skipped_symbols = {
        row["symbol"]
        for row in broker_rows
        if row.get("symbol") and row.get("skip_reason")
    }
    company_by_symbol = _company_ids_for(held_symbols | skipped_symbols)
    not_holdings = {
        company_by_symbol[symbol]
        for symbol in skipped_symbols
        if symbol in company_by_symbol
    }

    broker_by_company: dict[int, dict[str, Any]] = {}
    for row in broker_rows:
        if row.get("skip_reason") or row.get("cash_equivalent"):
            continue
        cid = company_by_symbol.get(row.get("symbol"))
        if cid is None:
            logger.warning(
                "Broker position %s has no company_id; leaving replay value",
                row.get("symbol"),
            )
            continue
        broker_by_company[cid] = row

    as_of_date = None
    if as_of:
        try:
            as_of_date = datetime.fromisoformat(str(as_of).replace("Z", "+00:00")).date()
        except ValueError:
            as_of_date = None

    company_ids = (set(state.holdings) | set(broker_by_company)) - not_holdings
    # Replay holds no per-position currency. Deriving it from the account (the
    # broker's own reporting currency) is correct for every SnapTrade account;
    # hard-coding CAD mis-labelled every USD holding that replay alone carried.
    fallback_currency = _account_currency(account_id) or "CAD"
    rows: list[dict[str, Any]] = []
    for cid in company_ids:
        holding = state.holdings.get(cid)
        broker = broker_by_company.get(cid)

        if broker is not None:
            units = _dec(broker.get("units"))
            unit_cost = _dec(broker.get("cost_basis"))
            quantity = units
            average_cost = unit_cost
            total_cost = units * unit_cost
            currency = (broker.get("currency") or fallback_currency)
            first_purchase_date = (
                broker.get("opening_date")
                or (holding.trade_date.isoformat() if holding and holding.trade_date else None)
            )
            last_transaction_date = (
                as_of_date.isoformat() if as_of_date else datetime.now(UTC).date().isoformat()
            )
        else:
            quantity = holding.quantity
            average_cost = holding.average_cost
            total_cost = holding.total_cost
            currency = fallback_currency
            first_purchase_date = (
                holding.trade_date.isoformat() if holding.trade_date else None
            )
            last_transaction_date = datetime.now(UTC).date().isoformat()

        rows.append(
            {
                "account_id": account_id,
                "company_id": cid,
                "symbol": holding.symbol if holding else broker.get("symbol"),
                "quantity": float(quantity),
                "average_cost": float(average_cost),
                "total_cost": float(total_cost),
                "realized_gain_loss": float(
                    holding.realized_gain_loss if holding else 0
                ),
                "currency": str(currency).upper(),
                "exchange_override": overrides.get(cid),
                "first_purchase_date": first_purchase_date,
                "last_transaction_date": last_transaction_date,
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )
    return rows
