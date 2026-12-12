# backend/services/snaptrade/reconcile.py
"""Cross-source account reconciliation for CSV import + SnapTrade.

The duplicate detector this replaces compared identity strings only. That is
correct for a CSV export that stores the institution account number, but blind
for brokerages whose CSV export uses a different handle (Wealthsimple exports
``H46312403CAD`` while SnapTrade reports ``non-registered-...``). No string
comparison can join those, so the matcher falls back to evidence the two rows
actually share:

* account type (both sides normalised to one vocabulary)
* the symbols currently held
* the symbols that ever appear in the transaction history

The result is a *suggestion* with a score and the evidence behind it. It is
never auto-confirmed: two TFSAs owned by spouses can hold the same ETFs, so the
user makes the final call through the link API.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from database import supabase
from infrastructure.repositories.account_link_repository import (
    AccountLinkRepository,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

logger = logging.getLogger(__name__)

# Minimum weighted score before a suggestion is written. Below this the rows
# are left alone: a bad suggestion is worse than none.
MIN_SCORE = 0.20
# A score this high is strong enough to surface first in the UI, but it is still
# a suggestion.
STRONG_SCORE = 0.45

# Weights sum to 1.0.
W_HOLDINGS = 0.50
W_TXNS = 0.30
W_CURRENCY = 0.10
W_TYPE = 0.10

_TYPE_ALIASES: dict[str, str] = {
    "tfsa": "tfsa",
    "rrsp": "rrsp",
    "rrif": "rrsp",
    "lira": "rrsp",
    "fhsa": "fhsa",
    "resp": "resp",
    "crypto": "crypto",
    "non-registered": "non_registered",
    "nonregistered": "non_registered",
    "non_registered": "non_registered",
    "personal": "non_registered",
    "individual": "non_registered",
    "margin": "non_registered",
    "taxable": "non_registered",
    "cash": "non_registered",
    "ira": "ira",
    "roth": "ira",
    "401k": "ira",
}


def canonical_account_type(value: str | None) -> str:
    """Map both vocabularies to one type used for candidate filtering.

    Unknown values stay ``other``; two ``other`` accounts are not considered
    compatible, because "both unknown" is not evidence of a match.
    """
    raw = str(value or "").strip().lower()
    if not raw:
        return "other"
    if raw in _TYPE_ALIASES:
        return _TYPE_ALIASES[raw]
    # Tolerate decorated forms such as "Wealthsimple Trade TFSA" or
    # "Non-registered (12403CAD)".
    for alias, canonical in _TYPE_ALIASES.items():
        if alias in raw:
            return canonical
    return "other"


def jaccard(left: Iterable[str], right: Iterable[str]) -> float:
    a = {str(x).upper() for x in left if x}
    b = {str(x).upper() for x in right if x}
    if not a or not b:
        return 0.0
    union = a | b
    if not union:
        return 0.0
    return len(a & b) / len(union)


def _normalise_identity(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = "".join(ch for ch in str(value).upper() if ch.isalnum())
    return cleaned or None


def _csv_symbols(account_id: int) -> set[str]:
    try:
        rows = (
            supabase.table("portfolio_holdings")
            .select("symbol")
            .eq("account_id", account_id)
            .execute()
        ).data or []
    except Exception as e:
        logger.warning("reconcile: holdings read failed for %s: %s", account_id, e)
        return set()
    return {str(r["symbol"]).upper() for r in rows if r.get("symbol")}


def _event_symbols(account_id: int) -> set[str]:
    try:
        rows = (
            supabase.table("portfolio_events")
            .select("data")
            .eq("aggregate_id", f"account_{account_id}")
            .eq("event_type", "transaction_imported")
            .execute()
        ).data or []
    except Exception as e:
        logger.warning("reconcile: event read failed for %s: %s", account_id, e)
        return set()
    symbols: set[str] = set()
    for row in rows:
        data = row.get("data") or {}
        symbol = data.get("symbol")
        if symbol:
            symbols.add(str(symbol).upper())
    return symbols


def _latest_live_symbols(broker_account_id: int) -> set[str]:
    """Current positions from the newest completed run (not an older snapshot)."""
    run_id = None
    try:
        runs = (
            supabase.table("portfolio_sync_runs")
            .select("sync_run_id")
            .eq("broker_account_id", broker_account_id)
            .eq("status", "completed")
            .order("sync_run_id", desc=True)
            .limit(1)
            .execute()
        ).data or []
        if runs:
            run_id = int(runs[0]["sync_run_id"])
    except Exception as e:
        logger.warning(
            "reconcile: sync-run read failed for broker account %s: %s",
            broker_account_id,
            e,
        )

    try:
        query = (
            supabase.table("portfolio_broker_positions")
            .select("symbol, skip_reason")
            .eq("broker_account_id", broker_account_id)
        )
        if run_id is not None:
            query = query.eq("sync_run_id", run_id)
        rows = query.execute().data or []
    except Exception as e:
        logger.warning(
            "reconcile: position read failed for broker account %s: %s",
            broker_account_id,
            e,
        )
        return set()
    return {
        str(r["symbol"]).upper()
        for r in rows
        if r.get("symbol")
    }


def _csv_candidates(user_id: int) -> list[dict[str, Any]]:
    try:
        return (
            supabase.table("portfolio_accounts")
            .select("account_id, user_id, account_name, account_type, currency, "
                    "account_external_id, data_source, is_active")
            .eq("user_id", user_id)
            .eq("data_source", "csv_import")
            .eq("is_active", True)
            .execute()
        ).data or []
    except Exception as e:
        logger.warning("reconcile: CSV candidate read failed for user %s: %s", user_id, e)
        return []


def _live_account(account_id: int) -> dict[str, Any] | None:
    try:
        rows = (
            supabase.table("portfolio_accounts")
            .select("account_id, user_id, account_name, account_type, currency, "
                    "account_external_id, data_source, is_active")
            .eq("account_id", account_id)
            .limit(1)
            .execute()
        ).data or []
    except Exception as e:
        logger.warning("reconcile: live account read failed for %s: %s", account_id, e)
        return None
    return rows[0] if rows else None


def _broker_identity(broker_account_id: int) -> dict[str, Any]:
    try:
        rows = (
            supabase.table("portfolio_broker_accounts")
            .select("institution_account_id, masked_number")
            .eq("broker_account_id", broker_account_id)
            .limit(1)
            .execute()
        ).data or []
    except Exception:
        return {}
    return rows[0] if rows else {}


def _already_decided(
    user_id: int, live_account_id: int
) -> tuple[set[int], set[int]]:
    """Sides already confirmed, and CSV ids already rejected for this live row."""
    confirmed: set[int] = set()
    rejected: set[int] = set()
    try:
        rows = (
            supabase.table("portfolio_account_links")
            .select("csv_account_id, live_account_id, status")
            .eq("user_id", user_id)
            .in_("status", ["confirmed", "rejected"])
            .execute()
        ).data or []
    except Exception as e:
        logger.warning("reconcile: link read failed for user %s: %s", user_id, e)
        return set(), set()
    for row in rows:
        csv_id = int(row["csv_account_id"])
        live_id = int(row["live_account_id"])
        if row["status"] == "confirmed":
            confirmed.update({csv_id, live_id})
        elif live_id == live_account_id:
            rejected.add(csv_id)
    return confirmed, rejected


def find_candidates(
    *,
    user_id: int,
    live_account_id: int,
    broker_account_id: int,
) -> list[dict[str, Any]]:
    """Scored CSV candidates for one live account, best first."""
    live = _live_account(live_account_id)
    if live is None or live.get("data_source") != "snaptrade":
        return []

    live_type = canonical_account_type(live.get("account_type"))
    if live_type == "other":
        return []
    live_symbols = _latest_live_symbols(broker_account_id)
    if not live_symbols:
        # An empty live account (e.g. a retired shell) has no evidence to match
        # against; never pair it on type alone.
        return []
    live_txns = _event_symbols(live_account_id)
    identity_row = _broker_identity(broker_account_id)
    live_signals = {
        _normalise_identity(identity_row.get("institution_account_id")),
        _normalise_identity(identity_row.get("masked_number")),
    }
    live_signals.discard(None)

    confirmed, rejected = _already_decided(user_id, live_account_id)

    scored: list[dict[str, Any]] = []
    for csv in _csv_candidates(user_id):
        csv_id = int(csv["account_id"])
        if csv_id in confirmed or csv_id in rejected:
            continue
        if canonical_account_type(csv.get("account_type")) != live_type:
            continue

        csv_symbols = _csv_symbols(csv_id)
        if not csv_symbols:
            continue
        csv_txns = _event_symbols(csv_id)
        holdings_overlap = jaccard(csv_symbols, live_symbols)
        txn_overlap = jaccard(csv_txns, live_txns)
        currency_match = 1.0 if (
            str(csv.get("currency") or "").upper()
            == str(live.get("currency") or "").upper()
        ) else 0.0
        type_match = 1.0

        csv_identity = _normalise_identity(csv.get("account_external_id"))
        method = "content"
        score = (
            W_HOLDINGS * holdings_overlap
            + W_TXNS * txn_overlap
            + W_CURRENCY * currency_match
            + W_TYPE * type_match
        )
        if csv_identity and csv_identity in live_signals:
            method = "identity"
            score = 1.0

        if score < MIN_SCORE:
            continue
        scored.append(
            {
                "csv_account_id": csv_id,
                "csv_account_name": csv.get("account_name"),
                "live_account_id": live_account_id,
                "match_method": method,
                "match_score": round(score, 4),
                "evidence": {
                    "confidence": "strong" if score >= STRONG_SCORE else "possible",
                    "account_type": live_type,
                    "holdings_overlap": round(holdings_overlap, 4),
                    "transaction_overlap": round(txn_overlap, 4),
                    "currency_match": currency_match,
                    "csv_symbols": len(csv_symbols),
                    "live_symbols": len(live_symbols),
                    "shared_symbols": sorted(csv_symbols & live_symbols)[:20],
                    "csv_transaction_symbols": len(csv_txns),
                    "live_transaction_symbols": len(live_txns),
                },
            }
        )

    scored.sort(key=lambda item: item["match_score"], reverse=True)
    if scored:
        for index, item in enumerate(scored):
            item["evidence"]["rank"] = index + 1
            item["evidence"]["runner_up_score"] = (
                scored[1]["match_score"] if len(scored) > 1 and index == 0 else None
            )
    return scored


def reconcile_live_account(
    *, account_id: int, broker_account_id: int
) -> dict[str, Any] | None:
    """Create or refresh the suggested link for one live account.

    Called after a sync writes positions, because the matcher needs the live
    holdings to compare. Best-effort: reconciliation must never fail a sync.
    """
    try:
        live = _live_account(account_id)
        if live is None or live.get("data_source") != "snaptrade":
            return None
        candidates = find_candidates(
            user_id=int(live["user_id"]),
            live_account_id=account_id,
            broker_account_id=broker_account_id,
        )
        if not candidates:
            return None
        top = candidates[0]
        repo = AccountLinkRepository()
        return repo.upsert_suggested(
            user_id=int(live["user_id"]),
            csv_account_id=int(top["csv_account_id"]),
            live_account_id=account_id,
            match_method=top["match_method"],
            match_score=float(top["match_score"]),
            evidence=top["evidence"],
        )
    except Exception as e:  # advisory; never break syncing
        logger.warning(
            "reconcile: failed for account %s / broker account %s: %s",
            account_id,
            broker_account_id,
            e,
        )
        return None
