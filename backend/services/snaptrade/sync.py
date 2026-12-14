"""SnapTrade -> portfolio sync orchestration (design §7, §8, §9).

Two authorities, kept separate on purpose:

* **positions** own quantity, average cost and total cost for connected accounts;
* **the event log** owns transaction history and realized gain/loss.

One sync run is per broker account and follows the design's fixed ordering
(§8.4): activities -> events, positions/cash -> snapshot tables, then the
holdings rebuild. The run row is the audit record, and a run that never reaches
``completed``/``partial`` is never read by the merge.

Idempotency: events are keyed from upstream content (``mapper.activity_identity``
-> ``csv_row_fingerprint``), and re-reading the overlap window appends zero rows.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from config import settings
from database import supabase
from domain.listing_identity import normalize_exchange, provider_lookup_symbol
from infrastructure.repositories.event_store import EventStore
from infrastructure.repositories.portfolio_repository import PortfolioRepository
from services.snaptrade.cash import build_cash_rows
from services.snaptrade.client import SnapTradeClient
from services.snaptrade.identity import assign_occurrences
from services.snaptrade.mapper import (
    MappedActivity,
    MappedPosition,
    map_activity,
    map_position,
)
from shared.portfolio_event_payload import build_transaction_event_data
from shared.transfer_reconciliation import reconcile_transfers

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)

PROVIDER = "snaptrade"
BROKERAGE_CODE = "snaptrade"
BROKERAGE_NAME = "SnapTrade"

#: Personal mode has no registered SnapTrade user, so the connection row cannot
#: carry the vendor's per-user id. This sentinel is stable per owner and is the
#: single Phase-1 assumption about ``snaptrade_user_id`` (design §4).
PERSONAL_USER_SENTINEL = "personal"

#: A run that stopped on the page cap is resumable. The exact marker is stored in
#: ``error_message`` so a resuming run cannot confuse it with a genuine failure.
PAGINATION_INCOMPLETE = "pagination_incomplete"
INITIAL_SYNC_INCOMPLETE = "initial_sync_incomplete"

_SECURITY_ACTIVITY_TYPES = {"Trade", "InternalSecurityTransfer"}


class SnapTradeConfigError(Exception):
    pass


class SnapTradeOwnershipError(SnapTradeConfigError):
    """The connection belongs to a user other than the configured owner.

    Not transient: retrying cannot change ownership. Callers must resolve it as
    a connection-scope decision (reassign, or mark the connection out of scope),
    never as a retryable failure.
    """


@dataclass
class SyncSummary:
    status: str = "completed"
    accounts: int = 0
    activities_fetched: int = 0
    events_appended: int = 0
    positions_fetched: int = 0
    holdings_written: int = 0
    cash_rows: int = 0
    runs: list[dict[str, Any]] = field(default_factory=list)
    unsupported: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "accounts": self.accounts,
            "activities_fetched": self.activities_fetched,
            "events_appended": self.events_appended,
            "positions_fetched": self.positions_fetched,
            "holdings_written": self.holdings_written,
            "cash_rows": self.cash_rows,
            "runs": self.runs,
            "unsupported": self.unsupported,
            "warnings": self.warnings,
            "errors": self.errors,
        }


# ---------------------------------------------------------------- configuration


def resolve_owner_user_id() -> int:
    """Fail closed: Personal mode without an owner is a configuration error."""
    if settings.SNAPTRADE_MODE != "personal":
        raise SnapTradeConfigError(
            "Commercial mode is not implemented in this slice; set SNAPTRADE_MODE=personal"
        )
    owner = settings.SNAPTRADE_PERSONAL_OWNER_USER_ID
    if not isinstance(owner, int) or owner <= 0:
        raise SnapTradeConfigError(
            "SNAPTRADE_PERSONAL_OWNER_USER_ID must be a positive integer in personal mode"
        )
    return owner


def assert_paper_policy() -> None:
    """Paper accounts are a sandbox affordance, never a production default.

    This is the professional handling of the live sandbox's all-paper accounts:
    production skips them outright; a non-production deployment may opt in, and
    even then every row persists ``is_paper=true`` so no consumer can mistake it
    for real money. A production deployment that tries to opt in fails at sync
    time rather than silently mixing simulated positions into an analysis.
    """
    environment = str(getattr(settings, "ENVIRONMENT", "development")).lower()
    if settings.SNAPTRADE_ALLOW_PAPER_ACCOUNTS and environment in {"staging", "production"}:
        raise SnapTradeConfigError(
            "SNAPTRADE_ALLOW_PAPER_ACCOUNTS must be false in staging/production"
        )


def ensure_brokerage() -> int:
    row = (
        supabase.table("portfolio_brokerages")
        .select("brokerage_id")
        .eq("brokerage_code", BROKERAGE_CODE)
        .limit(1)
        .execute()
    )
    if row.data:
        return int(row.data[0]["brokerage_id"])
    created = (
        supabase.table("portfolio_brokerages")
        .insert(
            {
                "brokerage_code": BROKERAGE_CODE,
                "brokerage_name": BROKERAGE_NAME,
                "country_code": "CA",
                "is_active": False,
                "parser_class": None,
            }
        )
        .execute()
    )
    return int(created.data[0]["brokerage_id"])


# -------------------------------------------------------------------- accounts


def _normalise_identity(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = "".join(ch for ch in str(value).upper() if ch.isalnum())
    return cleaned or None


def _is_masked(number: str | None) -> bool:
    if not number:
        return True
    return any(ch in str(number) for ch in "*#xX")


def account_identity(account: dict[str, Any]) -> tuple[str, str]:
    """Design §5.3 ranking; masked numbers are never an identity.

    ``Account.id`` is rank 3 and is a *transport handle*: the vendor regenerates
    it when a connection is deleted and re-added. It is used only when the
    institution supplies no stable signal at all.
    """
    institution = _normalise_identity(account.get("institution_account_id"))
    if institution:
        return "institution_account_id", institution
    number = account.get("number")
    if number and not _is_masked(number):
        normalised = _normalise_identity(number)
        if normalised:
            return "number", normalised
    return "snaptrade_account_id", str(account["id"])


def durable_account_key(source: str, value: str) -> str:
    """The provider-stable key stored in ``portfolio_accounts.account_external_id``.

    A reconnect changes ``Account.id`` but not the institution's own identifier,
    so this key is what makes one logical account survive a re-link (§5.3). The
    provider prefix keeps it disjoint from the CSV ``csv_<brokerage>_<hash>``
    scheme, so the two sources can never collide on the unique constraint.
    """
    return f"{PROVIDER}:{source}:{value}"


def durable_key_for_account(account: dict[str, Any]) -> str:
    return durable_account_key(*account_identity(account))


def durable_key_for_broker_account(row: dict[str, Any]) -> str:
    """Durable key from the **persisted** identity, not a fresh payload.

    ``/accounts/{id}/details`` may omit ``institution_account_id`` on a later
    read. Recomputing identity from that payload would silently fall back to the
    transient account id and re-key history, so once a mapping row exists it is
    the authority for identity.
    """
    return durable_account_key(
        str(row.get("identity_source") or "snaptrade_account_id"),
        str(row.get("identity_value") or row.get("snaptrade_account_id") or ""),
    )


def account_signals(account: dict[str, Any]) -> set[str]:
    """Every identity signal the account carries, normalised (design §5.4).

    A masked ``number`` is not a signal: its tail is shared by every account at
    the brokerage, so including it would make duplicate detection warn about
    unrelated accounts. This matches :func:`account_identity`.
    """
    values = {_normalise_identity(account.get("institution_account_id"))}
    number = account.get("number")
    if not _is_masked(number):
        values.add(_normalise_identity(number))
    return {value for value in values if value}


def _user_connection_ids(user_id: int) -> list[int]:
    rows = (
        supabase.table("portfolio_brokerage_connections")
        .select("connection_id")
        .eq("user_id", user_id)
        .execute()
    ).data or []
    return [int(row["connection_id"]) for row in rows]


def _find_broker_account_by_identity(
    user_id: int, source: str, value: str
) -> dict[str, Any] | None:
    """The account's existing mapping, across every connection of this user.

    Scoped by user because two users may legitimately connect the same joint
    account (§6.2). Ordered by ``broker_account_id`` so the oldest link wins
    deterministically if legacy duplicates already exist.
    """
    connection_ids = _user_connection_ids(user_id)
    if not connection_ids:
        return None
    rows = (
        supabase.table("portfolio_broker_accounts")
        .select("*")
        .in_("connection_id", connection_ids)
        .eq("identity_source", source)
        .eq("identity_value", value)
        .order("broker_account_id")
        .limit(1)
        .execute()
    ).data or []
    return rows[0] if rows else None


def detect_duplicate_account(user_id: int, account: dict[str, Any]) -> dict[str, Any] | None:
    """Identity-only duplicate check for a *different source* (§5.4).

    This is a fast path, not the whole reconciliation. It can only match when
    the CSV export stored a value that SnapTrade also exposes
    (``institution_account_id`` or an unmasked number). Brokerages whose CSV
    export uses a different handle -- Wealthsimple exports ``H46312403CAD``
    while SnapTrade reports ``non-registered-...`` -- cannot be joined by any
    string comparison. Those are matched after the first sync by
    :mod:`services.snaptrade.reconcile`, which scores account type plus symbol
    and transaction overlap and persists a suggested ``portfolio_account_links``
    row for the user to confirm.

    Same-provider matches are not duplicates: a reconnect re-links the existing
    SnapTrade account and is handled by the rebind path. Only a non-SnapTrade
    account (a CSV import, which stores its own account handle in
    ``account_external_id``) can represent the same brokerage account through an
    unreconcilable event stream, and that stays advisory.
    """
    signals = account_signals(account)
    if not signals:
        return None

    accounts = (
        supabase.table("portfolio_accounts")
        .select("account_id, account_external_id, brokerage_id")
        .eq("user_id", user_id)
        .execute()
    )
    provider_prefix = f"{PROVIDER}:"
    for row in accounts.data or []:
        external = str(row.get("account_external_id") or "")
        if external.startswith(provider_prefix):
            # Another SnapTrade row: identity resolution rebinds it, never warns.
            continue
        normalised = _normalise_identity(external)
        if normalised and normalised in signals:
            return {
                "warning": "duplicate_account",
                "account_id": row["account_id"],
                "matched_signal": normalised,
                "source": "portfolio_accounts",
            }
    return None


def _upsert_connection(user_id: int, authorization: dict[str, Any] | None, account: dict[str, Any]) -> int:
    authorization_id = (authorization or {}).get("id") or account.get("connection_id")
    brokerage = (authorization or {}).get("brokerage") or {}
    institution_name = (
        brokerage.get("display_name") or brokerage.get("name") or (authorization or {}).get("name")
    )
    status = "degraded" if (authorization or {}).get("disabled") else "active"
    payload = {
        "user_id": user_id,
        "provider": PROVIDER,
        "snaptrade_user_id": PERSONAL_USER_SENTINEL,
        "snaptrade_authorization_id": authorization_id,
        "institution_name": institution_name,
        "status": status,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    existing = (
        supabase.table("portfolio_brokerage_connections")
        .select("connection_id")
        .eq("user_id", user_id)
        .eq("snaptrade_authorization_id", authorization_id)
        .limit(1)
        .execute()
    )
    if existing.data:
        connection_id = int(existing.data[0]["connection_id"])
        supabase.table("portfolio_brokerage_connections").update(payload).eq(
            "connection_id", connection_id
        ).execute()
        return connection_id
    created = supabase.table("portfolio_brokerage_connections").insert(payload).execute()
    return int(created.data[0]["connection_id"])


def refresh_connection_status(connection_id: int) -> str:
    """Re-read the vendor authorization and persist ``active``/``degraded``.

    ``CONNECTION_UPDATED`` fires both when a connection recovers and when it
    breaks (design §12.3). Re-syncing without this check would hammer a dead
    brokerage, so the worker refreshes the status first and skips the sync while
    the connection is degraded. An authorization that vanished from the vendor
    list is ``degraded``: it cannot be confirmed healthy.
    """
    row = (
        supabase.table("portfolio_brokerage_connections")
        .select("snaptrade_authorization_id, status")
        .eq("connection_id", connection_id)
        .limit(1)
        .execute()
    )
    if not row.data:
        raise SnapTradeConfigError(f"connection {connection_id} not found")
    authorization_id = row.data[0]["snaptrade_authorization_id"]
    if row.data[0].get("status") == "superseded":
        # A superseded link was replaced by a newer connection for the same
        # accounts. Refreshing it would flip it back to ``active`` and let its
        # webhooks/resyncs compete with the authoritative link.
        return "superseded"

    client = SnapTradeClient()
    try:
        authorizations = {a["id"]: a for a in client.authorizations()}
    finally:
        client.close()

    authorization = authorizations.get(authorization_id)
    status = "degraded" if (authorization is None or authorization.get("disabled")) else "active"
    supabase.table("portfolio_brokerage_connections").update(
        {"status": status, "updated_at": datetime.now(UTC).isoformat()}
    ).eq("connection_id", connection_id).execute()
    return status


def _upsert_broker_account(
    *,
    user_id: int,
    connection_id: int,
    account_id: int,
    account: dict[str, Any],
) -> tuple[dict[str, Any], int | None]:
    """Persist the account mapping, **rebinding** the existing link on reconnect.

    Identity is resolved before the ``(connection_id, snaptrade_account_id)``
    pair: a reconnect supplies a new connection and a new ``Account.id`` for the
    same institution account, so keying on either would create a second mapping
    for one account. The existing row is moved to the new link in place, which
    keeps its sync history, cursor and authority flags.

    Returns ``(row, previous_connection_id)``. ``previous_connection_id`` is set
    only when this call moved the mapping off another connection, so the caller
    can mark that link ``superseded``.
    """
    identity_source, identity_value = account_identity(account)
    payload = {
        "connection_id": connection_id,
        "account_id": account_id,
        "snaptrade_account_id": account["id"],
        "institution_account_id": account.get("institution_account_id"),
        "display_name": account.get("display_name"),
        "masked_number": account.get("masked_account_number"),
        "account_category": account.get("kind"),
        "account_status": account.get("status"),
        "identity_source": identity_source,
        "identity_value": identity_value,
        "is_paper": bool(account.get("is_paper")),
        "sync_status": account.get("sync_status"),
        "updated_at": datetime.now(UTC).isoformat(),
    }
    existing = _find_broker_account_by_identity(user_id, identity_source, identity_value)
    if existing is None:
        # A row written before the durable identity scheme: same connection and
        # same upstream id still means the same mapping.
        rows = (
            supabase.table("portfolio_broker_accounts")
            .select("*")
            .eq("connection_id", connection_id)
            .eq("snaptrade_account_id", account["id"])
            .limit(1)
            .execute()
        ).data or []
        existing = rows[0] if rows else None
    if existing:
        broker_account_id = int(existing["broker_account_id"])
        previous_connection_id = int(existing["connection_id"])
        supabase.table("portfolio_broker_accounts").update(payload).eq(
            "broker_account_id", broker_account_id
        ).execute()
        return (
            {**existing, **payload, "broker_account_id": broker_account_id},
            previous_connection_id if previous_connection_id != connection_id else None,
        )
    created = supabase.table("portfolio_broker_accounts").insert(payload).execute()
    return created.data[0], None


def _portfolio_account(
    *,
    user_id: int,
    brokerage_id: int,
    account: dict[str, Any],
) -> int:
    """One logical account per provider-stable identity (§5.3).

    A reconnect presents a new ``Account.id`` for the same institution account.
    The existing mapping is resolved **by identity first**, so the portfolio row
    is reused and its ``account_external_id`` is normalised to the durable key.
    A CSV account is never reused: that cross-source case stays advisory (§5.4).
    """
    identity_source, identity_value = account_identity(account)
    durable_key = durable_account_key(identity_source, identity_value)
    existing = _find_broker_account_by_identity(user_id, identity_source, identity_value)
    repo = PortfolioRepository()

    if existing:
        account_id = int(existing["account_id"])
        # Keep the stored identity in lockstep with the mapping so a later
        # ``get_or_create`` resolves the same row (idempotent).
        supabase.table("portfolio_accounts").update(
            {"account_external_id": durable_key}
        ).eq("account_id", account_id).execute()
        return account_id

    currency = str(((account.get("net_value") or {}).get("currency")) or "USD").upper()
    record = repo.get_or_create_account(
        user_id=user_id,
        brokerage_id=brokerage_id,
        account_external_id=durable_key,
        account_name=(account.get("display_name") or "SnapTrade account")[:100],
        account_type=(account.get("raw_type") or account.get("kind") or "investment")[:50],
        currency=currency,
        data_source="snaptrade",
    )
    return int(record["account_id"])


# ------------------------------------------------------------------- sync runs


def _resumable_run(broker_account_id: int) -> dict[str, Any] | None:
    runs = (
        supabase.table("portfolio_sync_runs")
        .select("*")
        .eq("broker_account_id", broker_account_id)
        .eq("status", "partial")
        .eq("error_message", PAGINATION_INCOMPLETE)
        .order("started_at", desc=True)
        .limit(1)
        .execute()
    )
    return runs.data[0] if runs.data else None


def _update_run_progress(sync_run_id: int, **fields: Any) -> None:
    """Persist live progress for a running sync (design §6.5, §7.5 step H).

    The client polls ``GET /portfolio/snaptrade/sync/{run_id}`` while the run is
    ``running``. Counters written only at completion left that response at all
    zeros, so the UI could not say which account was importing or how far the
    transaction pages had advanced.

    A progress write is observability, never data integrity: a transient DB
    error must not abort a correctly running sync, so it is logged and the run
    continues. The terminal write in :func:`_finish_sync_run` is not best-effort.
    """
    try:
        supabase.table("portfolio_sync_runs").update(fields).eq(
            "sync_run_id", sync_run_id
        ).execute()
    except Exception:
        logger.warning("Could not record progress for sync run %s", sync_run_id, exc_info=True)


def _start_sync_run(
    *,
    broker_account_id: int,
    trigger: str,
    window_start: date | None,
    window_end: date | None,
    offset: int,
    sync_run_id: int | None = None,
) -> int:
    """Create a run, or claim a run the endpoint/enqueuer already created.

    The manual/webhook path persists the ``pending`` row before the job exists, so
    the API can return an id immediately. ``pending -> running`` is the only state
    transition performed here; the window and offset are fixed for that run.

    ``started_at`` is reset when the claim happens: a pending row is created at
    enqueue time, which may be a delayed initial sync or a queued manual request,
    and reporting elapsed time from enqueue made ETA estimates include time spent
    waiting for a worker.
    """
    started_at = datetime.now(UTC).isoformat()
    payload = {
        "trigger": trigger,
        "status": "running",
        "phase": "starting",
        "started_at": started_at,
        "window_start": window_start.isoformat() if window_start else None,
        "window_end": window_end.isoformat() if window_end else None,
        "activities_page_offset": offset,
        "activities_total": None,
        "completed_at": None,
    }
    if sync_run_id is not None:
        supabase.table("portfolio_sync_runs").update(payload).eq(
            "sync_run_id", sync_run_id
        ).execute()
        return sync_run_id
    created = (
        supabase.table("portfolio_sync_runs")
        .insert(
            {
                **payload,
                "broker_account_id": broker_account_id,
            }
        )
        .execute()
    )
    return int(created.data[0]["sync_run_id"])


def _finish_sync_run(
    sync_run_id: int,
    *,
    status: str,
    counters: dict[str, Any],
    error: str | None = None,
) -> None:
    payload = {
        "status": status,
        "completed_at": datetime.now(UTC).isoformat(),
        "error_message": error,
    }
    if status == "failed":
        # A failure can happen after some counters were already persisted
        # incrementally (one page of transactions, positions read, events
        # written). Overwriting them with the in-memory zero defaults would make
        # the progress the user just watched disappear at the moment it matters.
        payload.update({key: value for key, value in counters.items() if value})
    else:
        payload["phase"] = "done"
        payload.update(counters)
    supabase.table("portfolio_sync_runs").update(payload).eq(
        "sync_run_id", sync_run_id
    ).execute()


# ------------------------------------------------------------------ companies


def _canonical_exchange(exchange: str | None) -> str | None:
    if not exchange:
        return None
    try:
        return normalize_exchange(exchange)
    except Exception:
        return None


def _canadian_hint(symbol: str, exchange: str | None) -> bool:
    if str(symbol or "").upper().endswith(("-TO", "-V", "-NE")):
        return True
    return _canonical_exchange(exchange) in {"TSX", "TSXV", "NEO"}


def _resolve_existing_company(symbol: str, exchange: str | None) -> int | None:
    """Resolve a stored symbol to an existing company through the security master.

    A broker feed that names the TSX-listed Apple CDR ``AAPL-TO`` must resolve to
    the *existing* CDR listing, not mint a second company beside ``AAPL``. Order:

    1. exact listing by provider symbol (``ENB.TO``);
    2. a CDR of the same base symbol (``AAPL`` -> the CDR security);
    3. a Canadian listing of the same base symbol (``BEP-UN``);
    4. no match.
    """
    provider = provider_lookup_symbol(symbol, exchange)
    base = provider
    for suffix in (".TO", ".V", ".NE"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break

    try:
        exact = (
            supabase.table("securities")
            .select("company_id")
            .eq("provider_symbol", provider)
            .limit(1)
            .execute()
        )
        if exact.data:
            return int(exact.data[0]["company_id"])

        if not _canadian_hint(symbol, exchange) or not base:
            return None

        cdr = (
            supabase.table("securities")
            .select("company_id")
            .eq("symbol", base)
            .eq("kind", "CDR")
            .limit(1)
            .execute()
        )
        if cdr.data:
            return int(cdr.data[0]["company_id"])

        local = (
            supabase.table("securities")
            .select("company_id, exchange")
            .eq("symbol", base)
            .in_("exchange", ["TSX", "TSXV", "NEO"])
            .limit(1)
            .execute()
        )
        if local.data:
            return int(local.data[0]["company_id"])
    except Exception as exc:
        logger.warning("Security-master lookup for %s failed (%s); falling back", symbol, exc)
    return None


def _resolve_companies(rows: list[MappedActivity], positions: list[MappedPosition]) -> dict[str, int]:
    """Resolve every symbol that must point at a ``companies`` row.

    Resolution order is: security master (existing listing), existing company
    ticker, then a minimal create. Exchange/currency come from the upstream
    instrument, so a created row carries the real venue instead of ``UNKNOWN``.
    """
    wanted: dict[str, dict[str, str | None]] = {}
    for row in rows:
        if row.symbol and row.activity_type in _SECURITY_ACTIVITY_TYPES | {"Dividend", "WithdrawalTax"}:
            wanted.setdefault(row.symbol, {"currency": row.currency, "exchange": row.exchange})
    for position in positions:
        if position.symbol and position.skip_reason is None:
            wanted.setdefault(
                position.symbol,
                {"currency": position.currency, "exchange": position.exchange},
            )
    if not wanted:
        return {}

    existing = (
        supabase.table("companies")
        .select("ticker_symbol, company_id")
        .in_("ticker_symbol", sorted(wanted))
        .execute()
    )
    ticker_map = {row["ticker_symbol"]: int(row["company_id"]) for row in existing.data or []}

    mapping: dict[str, int] = {}
    for symbol in sorted(wanted):
        # The security master takes precedence over a raw ticker match: a stale
        # duplicate company row must not win over the real listing identity.
        resolved = _resolve_existing_company(symbol, wanted[symbol].get("exchange"))
        if resolved is not None:
            mapping[symbol] = resolved
            continue
        if symbol in ticker_map:
            mapping[symbol] = ticker_map[symbol]
            continue

        exchange = _canonical_exchange(wanted[symbol].get("exchange")) or "UNKNOWN"
        payload = {
            "ticker_symbol": symbol,
            "company_name": symbol,
            "exchange": exchange,
            "currency": wanted[symbol].get("currency") or "USD",
        }
        try:
            created = supabase.table("companies").insert(payload).execute()
            if created.data:
                mapping[symbol] = int(created.data[0]["company_id"])
        except Exception as exc:
            logger.warning("Company insert for %s failed (%s); re-reading", symbol, exc)
            again = (
                supabase.table("companies")
                .select("company_id")
                .eq("ticker_symbol", symbol)
                .limit(1)
                .execute()
            )
            if again.data:
                mapping[symbol] = int(again.data[0]["company_id"])
    return mapping


# -------------------------------------------------------------------- activities


def _initial_sync_complete(account: dict[str, Any]) -> bool:
    transactions = (account.get("sync_status") or {}).get("transactions")
    if isinstance(transactions, dict):
        return bool(transactions.get("initial_sync_completed"))
    return False


def _window(
    broker_account: dict[str, Any], account: dict[str, Any]
) -> tuple[date | None, date | None]:
    """First run: full history. Incremental: cursor - overlap .. today (§7.2)."""
    cursor = broker_account.get("activities_cursor")
    if not cursor:
        return None, None
    try:
        cursor_date = date.fromisoformat(str(cursor)[:10])
    except ValueError:
        return None, None
    start = cursor_date - timedelta(days=settings.SNAPTRADE_SYNC_OVERLAP_DAYS)
    return start, datetime.now(UTC).date()


def _fetch_activities(
    client: SnapTradeClient,
    *,
    snaptrade_account_id: str,
    activity_account_id: str,
    window_start: date | None,
    window_end: date | None,
    start_offset: int,
    unsupported: dict[tuple[str, str], dict[str, Any]],
    on_progress: Callable[[int, int | None], None] | None = None,
) -> tuple[list[MappedActivity], int, bool, int]:
    """Page the transactions endpoint.

    Returns ``(rows, next_offset, complete, fetched)`` where ``fetched`` is the
    raw row count the vendor delivered, including rows rejected as unsupported.
    ``activities_fetched`` must report what was fetched: counting only the rows
    that happened to map would make a payload of rejected crypto/option rows
    look like an empty account.

    ``activity_account_id`` is the **durable** account identity that feeds the
    event fingerprint. It deliberately is not ``snaptrade_account_id``: the
    vendor regenerates that id on reconnects, and keying history on it would
    re-import the whole account after every re-link (§11.2, R-17).

    Termination is ``pagination.total``; the page cap yields ``complete=False``
    and the caller records ``pagination_incomplete`` so the next run resumes the
    same query at the exact offset (§7.2).
    """
    offset = start_offset
    fetched = 0
    rows: list[MappedActivity] = []
    for page_index in range(settings.SNAPTRADE_MAX_PAGES):
        page = client.transactions(
            snaptrade_account_id,
            offset=offset,
            limit=settings.SNAPTRADE_PAGE_LIMIT,
            start_date=window_start.isoformat() if window_start else None,
            end_date=window_end.isoformat() if window_end else None,
        )
        data = page.get("data") or []
        fetched += len(data)
        for raw in data:
            mapped, reason = map_activity(raw, activity_account_id)
            if reason:
                kind = str(raw.get("type") or "unknown").upper()
                # Key on (type, reason): one type can be rejected for different
                # reasons (a crypto BUY vs a BUY with a missing priced_in), and
                # collapsing them would advertise the first reason for both.
                bucket = unsupported.setdefault(
                    (kind, reason),
                    {"activity_type": kind, "reason": reason, "count": 0},
                )
                bucket["count"] += 1
                continue
            rows.extend(mapped)

        total = (page.get("pagination") or {}).get("total")
        offset += len(data)
        if on_progress is not None:
            # Report after each page so the poller sees movement during a
            # multi-page read. ``total`` is the vendor's own pagination count;
            # when absent the client shows the fetched count without a fraction.
            on_progress(fetched, int(total) if total is not None else None)
        if not data:
            return rows, offset, True, fetched
        if total is not None and offset >= int(total):
            return rows, offset, True, fetched
        if page_index == settings.SNAPTRADE_MAX_PAGES - 1:
            return rows, offset, False, fetched
        time.sleep(0.7)  # stay under the per-account request budget
    return rows, offset, False, fetched


def _append_events(
    account_id: int, rows: list[tuple[MappedActivity, str, int | None]]
) -> int:
    if not rows:
        return 0
    store = EventStore()
    existing = store.get_existing_idempotency_keys([key for _, key, _ in rows])
    new_events: list[dict[str, Any]] = []
    for row, key, company_id in rows:
        if key in existing:
            continue
        new_events.append(
            {
                "event_type": "transaction_imported",
                "aggregate_id": f"account_{account_id}",
                "aggregate_type": "account",
                "data": build_transaction_event_data(
                    account_id=account_id,
                    company_id=company_id,
                    transaction_date=row.transaction_date,
                    settlement_date=row.settlement_date,
                    activity_type=row.activity_type,
                    activity_sub_type=row.activity_sub_type,
                    direction=row.direction,
                    symbol=row.symbol,
                    security_name=row.security_name,
                    exchange_override=row.exchange_override,
                    quantity=float(row.quantity) if row.quantity is not None else None,
                    unit_price=float(row.unit_price) if row.unit_price is not None else None,
                    net_cash_amount=float(row.net_cash_amount),
                    currency=row.currency,
                    notes=row.description,
                ),
                "metadata": {"entry_source": "snaptrade_sync"},
                "idempotency_key": key,
            }
        )
    if not new_events:
        return 0
    store.append_events_batch(new_events)
    prior = store.get_transfer_legs([account_id])
    try:
        reconcile_transfers(new_events, prior_events=prior)
    except Exception as exc:  # reconciliation is advisory, never fatal
        logger.warning("Transfer reconciliation failed (non-fatal): %s", exc)
    return len(new_events)


# --------------------------------------------------------------------- positions


def _write_positions(
    *,
    broker_account_id: int,
    sync_run_id: int,
    as_of: datetime,
    positions: list[MappedPosition],
    warnings: list[str],
) -> None:
    rows: list[dict[str, Any]] = []
    skipped: dict[str, int] = {}
    for position in positions:
        if position.symbol is None:
            warnings.append(
                f"position without a resolvable symbol skipped ({position.instrument_kind})"
            )
            continue
        if position.cost_flag:
            warnings.append(f"{position.symbol}: {position.cost_flag}")
        # Cash-equivalents are reported through the cash path, not dropped, so
        # they are not a "not shown" warning (§8.5).
        if (
            position.skip_reason
            and position.skip_reason != "cash_equivalent_position"
        ):
            skipped[position.skip_reason] = skipped.get(position.skip_reason, 0) + 1
        raw = position.raw
        rows.append(
            {
                "broker_account_id": broker_account_id,
                "sync_run_id": sync_run_id,
                "as_of": as_of.isoformat(),
                "symbol": position.symbol,
                "instrument_kind": position.instrument_kind,
                "units": float(position.units),
                "price": float(position.price),
                "cost_basis": float(position.unit_cost),
                "average_purchase_price": (
                    float(position.unit_cost)
                    if raw.get("average_purchase_price") is not None
                    else None
                ),
                "currency": position.currency,
                "opening_date": raw.get("opening_date"),
                "cash_equivalent": position.cash_equivalent,
                "skip_reason": position.skip_reason,
                "raw_position": raw,
            }
        )
    if rows:
        supabase.table("portfolio_broker_positions").upsert(
            rows, on_conflict="sync_run_id,symbol"
        ).execute()
    for reason, count in sorted(skipped.items()):
        warnings.append(f"{count} position(s) not shown ({reason})")


def _write_cash(
    *,
    broker_account_id: int,
    sync_run_id: int,
    as_of: datetime,
    balances: list[dict[str, Any]],
    positions: list[MappedPosition],
) -> int:
    rows = build_cash_rows(balances, positions)
    if not rows:
        return 0
    # ``build_cash_rows`` keeps ``Decimal`` for exact summation on the read path;
    # the wire payload must be JSON, so float it here. ``dec`` does not quantize,
    # so this round-trips the vendor's own JSON number exactly.
    payload = [
        {
            "broker_account_id": broker_account_id,
            "sync_run_id": sync_run_id,
            "as_of": as_of.isoformat(),
            "currency": row["currency"],
            "cash": float(row["cash"]),
            "buying_power": (
                None if row["buying_power"] is None else float(row["buying_power"])
            ),
            "source": row["source"],
        }
        for row in rows
    ]
    supabase.table("portfolio_broker_cash").upsert(
        payload, on_conflict="sync_run_id,currency,source"
    ).execute()
    return len(payload)


# --------------------------------------------------------------- per-account run


def _sync_account(
    client: SnapTradeClient,
    *,
    account: dict[str, Any],
    account_id: int,
    broker_account: dict[str, Any],
    trigger: str,
    summary: SyncSummary,
    stale_upstream: bool,
    sync_run_id: int | None = None,
) -> dict[str, Any]:
    broker_account_id = int(broker_account["broker_account_id"])
    snaptrade_account_id = account["id"]
    # History is keyed on the persisted durable identity, never the vendor's
    # per-connection account id, so a re-link replays to the same keys (§11.2).
    activity_account_id = durable_key_for_broker_account(
        {**broker_account, "snaptrade_account_id": snaptrade_account_id}
    )
    unsupported: dict[tuple[str, str], dict[str, Any]] = {}
    warnings: list[str] = []

    resumable = _resumable_run(broker_account_id)
    if resumable:
        window_start = resumable.get("window_start")
        window_end = resumable.get("window_end")
        window_start = date.fromisoformat(str(window_start)[:10]) if window_start else None
        window_end = date.fromisoformat(str(window_end)[:10]) if window_end else None
        offset = int(resumable.get("activities_page_offset") or 0)
    else:
        window_start, window_end = _window(broker_account, account)
        offset = 0

    sync_run_id = _start_sync_run(
        broker_account_id=broker_account_id,
        trigger=trigger,
        window_start=window_start,
        window_end=window_end,
        offset=offset,
        sync_run_id=sync_run_id,
    )
    counters: dict[str, Any] = {
        "activities_page_offset": offset,
        "activities_fetched": 0,
        "events_appended": 0,
        "positions_fetched": 0,
        "holdings_written": 0,
        "unsupported_types": [],
        "warnings": [],
        "stale_upstream": False,
    }

    try:
        if not _initial_sync_complete(account):
            _finish_sync_run(
                sync_run_id,
                status="partial",
                counters=counters,
                error=INITIAL_SYNC_INCOMPLETE,
            )
            return {
                "brokerAccountId": broker_account_id,
                "syncRunId": sync_run_id,
                "status": "partial",
                "reason": INITIAL_SYNC_INCOMPLETE,
            }

        # 1. activities -> events (§8.4)
        _update_run_progress(sync_run_id, phase="activities")
        activity_rows, next_offset, complete, fetched = _fetch_activities(
            client,
            snaptrade_account_id=snaptrade_account_id,
            activity_account_id=activity_account_id,
            window_start=window_start,
            window_end=window_end,
            start_offset=offset,
            unsupported=unsupported,
            on_progress=lambda fetched_so_far, total: _update_run_progress(
                sync_run_id,
                phase="activities",
                activities_fetched=fetched_so_far,
                activities_total=total,
            ),
        )
        counters["activities_fetched"] = fetched
        counters["activities_page_offset"] = next_offset
        if not complete:
            counters["unsupported_types"] = list(unsupported.values())
            counters["warnings"] = warnings
            _finish_sync_run(
                sync_run_id,
                status="partial",
                counters=counters,
                error=PAGINATION_INCOMPLETE,
            )
            return {
                "brokerAccountId": broker_account_id,
                "syncRunId": sync_run_id,
                "status": "partial",
                "reason": PAGINATION_INCOMPLETE,
            }

        # 2. positions + balances -> snapshot tables
        _update_run_progress(sync_run_id, phase="positions")
        positions_payload = client.positions(snaptrade_account_id) or {}
        positions_as_of = _parse_as_of(
            (positions_payload.get("data_freshness") or {}).get("as_of")
        )
        holdings_unavailable = bool(
            positions_payload.get("holdings_unavailable")
            or (positions_payload.get("data_freshness") or {}).get("holdings_unavailable")
        )
        mapped_positions = [] if holdings_unavailable else [
            map_position(raw) for raw in positions_payload.get("results") or []
        ]
        counters["positions_fetched"] = len(mapped_positions)
        _update_run_progress(sync_run_id, positions_fetched=len(mapped_positions))
        if holdings_unavailable:
            # Design §8.5: the brokerage returns no positions. Revert to replay
            # truth rather than projecting an empty batch as a liquidation.
            supabase.table("portfolio_broker_accounts").update(
                {"position_authority": False}
            ).eq("broker_account_id", broker_account_id).execute()
            broker_account["position_authority"] = False
            warnings.append("positions not provided by brokerage")

        companies = _resolve_companies(activity_rows, mapped_positions)
        event_rows = [
            (row, key, companies.get(row.symbol) if row.symbol else None)
            for row, key in assign_occurrences(activity_rows)
        ]
        _update_run_progress(sync_run_id, phase="events")
        counters["events_appended"] = _append_events(account_id, event_rows)
        _update_run_progress(sync_run_id, events_appended=counters["events_appended"])

        if not holdings_unavailable:
            _write_positions(
                broker_account_id=broker_account_id,
                sync_run_id=sync_run_id,
                as_of=positions_as_of,
                positions=mapped_positions,
                warnings=warnings,
            )

        _update_run_progress(sync_run_id, phase="balances")
        balances = client.balances(snaptrade_account_id) or []
        cash_rows = _write_cash(
            broker_account_id=broker_account_id,
            sync_run_id=sync_run_id,
            as_of=positions_as_of,
            balances=balances,
            positions=mapped_positions,
        )

        # 3. broker-account timestamps / cursor
        supabase.table("portfolio_broker_accounts").update(
            {
                "positions_synced_at": positions_as_of.isoformat(),
                "balances_synced_at": datetime.now(UTC).isoformat(),
                "activities_cursor": (
                    window_end.isoformat() if window_end else datetime.now(UTC).date().isoformat()
                ),
                "updated_at": datetime.now(UTC).isoformat(),
            }
        ).eq("broker_account_id", broker_account_id).execute()

        # 4. holdings rebuild (merge reads the batch written above)
        _update_run_progress(sync_run_id, phase="finalizing")
        from services.event_projection_handler import EventProjectionHandler

        handler = EventProjectionHandler()
        handler.rebuild_account(account_id, sync_run_id=sync_run_id)
        holdings = (
            supabase.table("portfolio_holdings")
            .select("holding_id", count="exact")
            .eq("account_id", account_id)
            .execute()
        )
        counters["holdings_written"] = holdings.count or len(holdings.data or [])
        _update_run_progress(sync_run_id, holdings_written=counters["holdings_written"])

        counters["unsupported_types"] = list(unsupported.values())
        counters["warnings"] = warnings
        counters["stale_upstream"] = stale_upstream
        summary.warnings.extend(warnings)
        _finish_sync_run(sync_run_id, status="completed", counters=counters)

        # Cross-source reconciliation (CSV import vs this live account). The
        # live positions are persisted now, so the matcher can compare them with
        # the CSV rows. Advisory only: a failure here must never fail the sync.
        try:
            from services.snaptrade.dividends import project_dividends_for_account
            from services.snaptrade.reconcile import reconcile_live_account

            # Live dividends exist only in the event log; project them into the
            # derived table the overview and Dividends tab read.
            try:
                project_dividends_for_account(int(account_id))
            except Exception:
                logger.warning(
                    "Dividend projection skipped for account %s",
                    account_id,
                    exc_info=True,
                )

            reconcile_live_account(
                account_id=int(account_id),
                broker_account_id=broker_account_id,
            )
        except Exception:
            logger.warning(
                "Cross-source account reconciliation skipped for account %s",
                account_id,
                exc_info=True,
            )

        return {
            "brokerAccountId": broker_account_id,
            "syncRunId": sync_run_id,
            "status": "completed",
            "activitiesFetched": counters["activities_fetched"],
            "eventsAppended": counters["events_appended"],
            "positionsFetched": counters["positions_fetched"],
            "holdingsWritten": counters["holdings_written"],
            "cashRows": cash_rows,
        }
    except Exception as exc:
        logger.exception("SnapTrade sync failed for account %s", snaptrade_account_id)
        counters["unsupported_types"] = list(unsupported.values())
        counters["warnings"] = warnings
        _finish_sync_run(sync_run_id, status="failed", counters=counters, error=str(exc))
        summary.errors.append(f"{snaptrade_account_id}: {exc}")
        return {
            "brokerAccountId": broker_account_id,
            "syncRunId": sync_run_id,
            "status": "failed",
            "error": str(exc),
        }


def _parse_as_of(raw: Any) -> datetime:
    if not raw:
        return datetime.now(UTC)
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(UTC)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


# ------------------------------------------------------------------ entrypoints


def _skip_reason(account: dict[str, Any]) -> str | None:
    """Design §5.2 filter, returned as the reason so callers report it verbatim."""
    if account.get("kind") != "investment":
        return f"skipped non-investment kind {account.get('kind')!r}"
    if account.get("is_paper") and not settings.SNAPTRADE_ALLOW_PAPER_ACCOUNTS:
        return "skipped paper account (SNAPTRADE_ALLOW_PAPER_ACCOUNTS=false)"
    if account.get("status") in {"closed", "archived"}:
        return f"skipped {account.get('status')} account"
    return None


def _bound_authorization_id(user_id: int, source: str, value: str) -> str | None:
    row = _find_broker_account_by_identity(user_id, source, value)
    if not row:
        return None
    connection = (
        supabase.table("portfolio_brokerage_connections")
        .select("snaptrade_authorization_id")
        .eq("connection_id", row["connection_id"])
        .limit(1)
        .execute()
    ).data or []
    return connection[0].get("snaptrade_authorization_id") if connection else None


def _select_account_link(
    owner: int, candidates: list[dict[str, Any]], authorization_id: str | None
) -> dict[str, Any]:
    """Pick the one upstream row that owns a durable identity.

    An explicit authorization is a user (re)link and always wins. A background
    run keeps whichever authorization is already bound, so a stale duplicate
    authorization can never flip the link back and forth; if nothing is bound
    yet, the lowest ``(connection_id, account id)`` wins deterministically.
    """
    if authorization_id:
        return candidates[0]
    source, value = account_identity(candidates[0])
    bound = _bound_authorization_id(owner, source, value)
    if bound:
        for candidate in candidates:
            if candidate.get("connection_id") == bound:
                return candidate
    return sorted(
        candidates,
        key=lambda candidate: (
            str(candidate.get("connection_id") or ""),
            str(candidate["id"]),
        ),
    )[0]


def _mark_superseded(connection_ids: set[int]) -> None:
    """Retire a link whose last account was rebound to a newer connection.

    Only a connection with no remaining mappings is retired: if it still owns a
    different account it remains a valid link. ``revoked`` is never overwritten.
    """
    for connection_id in connection_ids:
        remaining = (
            supabase.table("portfolio_broker_accounts")
            .select("broker_account_id")
            .eq("connection_id", connection_id)
            .limit(1)
            .execute()
        ).data or []
        if remaining:
            continue
        supabase.table("portfolio_brokerage_connections").update(
            {"status": "superseded", "updated_at": datetime.now(UTC).isoformat()}
        ).eq("connection_id", connection_id).neq("status", "revoked").execute()


def map_snaptrade_accounts(
    *,
    owner: int,
    client: SnapTradeClient,
    authorization_id: str | None = None,
) -> dict[str, Any]:
    """Filter upstream accounts and persist connection/account mapping.

    Returns ``{"accounts": [...], "warnings": [...], "superseded_connections":
    [...]}`` where each account entry is ``{account, account_id, broker_account,
    authorization}``. No sync work is performed: the callback must be able to
    persist a connection without holding the HTTP request open for minutes.

    Accounts are grouped by :func:`durable_key_for_account` so two live
    authorizations that expose the same institution account produce **one**
    logical mapping. Re-linking an account rebinds its existing mapping to the
    new connection and retires the old link instead of duplicating the account
    (design §5.3, R-17).
    """
    brokerage_id = ensure_brokerage()
    authorizations = {a["id"]: a for a in client.authorizations()}
    accounts = client.accounts_all()
    warnings: list[str] = []
    mapped: list[dict[str, Any]] = []
    superseded: set[int] = set()

    grouped: dict[str, list[dict[str, Any]]] = {}
    for account in accounts:
        if authorization_id and account.get("connection_id") != authorization_id:
            continue
        reason = _skip_reason(account)
        if reason:
            warnings.append(f"{account.get('display_name')}: {reason}")
            continue
        grouped.setdefault(durable_key_for_account(account), []).append(account)

    for key, candidates in grouped.items():
        account = _select_account_link(owner, candidates, authorization_id)
        for other in candidates:
            if other is account:
                continue
            warnings.append(
                f"{other.get('display_name')}: duplicate_link "
                f"(same account {key}; using connection {account.get('connection_id')})"
            )

        duplicate = detect_duplicate_account(owner, account)
        if duplicate:
            warnings.append(
                f"{account.get('display_name')}: {duplicate['warning']} "
                f"(existing account {duplicate['account_id']}, signal {duplicate['matched_signal']})"
            )

        authorization = authorizations.get(account.get("connection_id"))
        connection_id = _upsert_connection(owner, authorization, account)
        account_id = _portfolio_account(
            user_id=owner, brokerage_id=brokerage_id, account=account
        )
        broker_account, previous_connection_id = _upsert_broker_account(
            user_id=owner,
            connection_id=connection_id,
            account_id=account_id,
            account=account,
        )
        if previous_connection_id is not None:
            superseded.add(previous_connection_id)
        mapped.append(
            {
                "account": account,
                "account_id": account_id,
                "broker_account": broker_account,
                "authorization": authorization,
            }
        )

    _mark_superseded(superseded)
    return {
        "accounts": mapped,
        "warnings": warnings,
        "superseded_connections": sorted(superseded),
    }


def execute_sync_run(sync_run_id: int, *, client: SnapTradeClient | None = None) -> dict[str, Any]:
    """Execute one already-persisted ``pending`` run (job handler entry point).

    The run id is created before the job so the API can return it for polling
    (design §15). Everything the run needs is re-read here: account metadata from
    ``/accounts/{id}/details`` and the cursor/authority from the broker-account
    row, never from the job payload, which may be stale by the time it is claimed.
    """
    assert_paper_policy()
    resolved_owner = resolve_owner_user_id()

    run = (
        supabase.table("portfolio_sync_runs")
        .select("*")
        .eq("sync_run_id", sync_run_id)
        .limit(1)
        .execute()
    )
    if not run.data:
        raise SnapTradeConfigError(f"sync run {sync_run_id} not found")
    run_row = run.data[0]

    broker = (
        supabase.table("portfolio_broker_accounts")
        .select("*")
        .eq("broker_account_id", run_row["broker_account_id"])
        .limit(1)
        .execute()
    )
    if not broker.data:
        raise SnapTradeConfigError(
            f"broker account {run_row['broker_account_id']} not found"
        )
    broker_account = broker.data[0]

    connection = (
        supabase.table("portfolio_brokerage_connections")
        .select("user_id, status")
        .eq("connection_id", broker_account["connection_id"])
        .limit(1)
        .execute()
    )
    if not connection.data:
        raise SnapTradeConfigError(
            f"connection {broker_account['connection_id']} not found"
        )
    if int(connection.data[0]["user_id"]) != resolved_owner:
        raise SnapTradeOwnershipError(
            "sync run belongs to a connection outside the configured Personal owner"
        )

    own_client = client is None
    client = client or SnapTradeClient()
    summary = SyncSummary()
    try:
        account = client.account_details(broker_account["snaptrade_account_id"])
        result = _sync_account(
            client,
            account=account,
            account_id=int(broker_account["account_id"]),
            broker_account=broker_account,
            trigger=run_row["trigger"],
            summary=summary,
            stale_upstream=connection.data[0].get("status") != "active",
            sync_run_id=sync_run_id,
        )
    finally:
        if own_client:
            client.close()
    return result


def sync_all(
    *,
    client: SnapTradeClient | None = None,
    trigger: str = "manual",
    connection_id: int | None = None,
    run_ids: dict[int, int] | None = None,
) -> dict[str, Any]:
    """Run one idempotent sync for the configured Personal owner.

    ``run_ids`` maps ``broker_account_id -> sync_run_id`` for runs the caller has
    already persisted (manual sync, initial backstop). Accounts without an entry
    get a run created here.
    """
    assert_paper_policy()
    owner = resolve_owner_user_id()
    summary = SyncSummary()
    own_client = client is None
    client = client or SnapTradeClient()
    try:
        authorization_id = None
        if connection_id is not None:
            scoped = (
                supabase.table("portfolio_brokerage_connections")
                .select("snaptrade_authorization_id, user_id")
                .eq("connection_id", connection_id)
                .limit(1)
                .execute()
            )
            if not scoped.data:
                raise SnapTradeConfigError(f"connection {connection_id} not found")
            if int(scoped.data[0]["user_id"]) != owner:
                # Out of scope, not a failure: never map another user's
                # authorization into the configured owner's portfolio.
                logger.warning(
                    "Skipping sync for connection %s: owned by user %s, not the "
                    "configured owner %s",
                    connection_id, scoped.data[0]["user_id"], owner,
                )
                summary.warnings.append("connection_out_of_scope")
                summary.status = "partial"
                return summary.as_dict()
            authorization_id = scoped.data[0]["snaptrade_authorization_id"]

        mapping = map_snaptrade_accounts(
            owner=owner, client=client, authorization_id=authorization_id
        )
        summary.warnings.extend(mapping["warnings"])

        for entry in mapping["accounts"]:
            account = entry["account"]
            authorization = entry["authorization"]
            broker_account = entry["broker_account"]
            result = _sync_account(
                client,
                account=account,
                account_id=entry["account_id"],
                broker_account=broker_account,
                trigger=trigger,
                summary=summary,
                stale_upstream=bool((authorization or {}).get("disabled")),
                sync_run_id=(run_ids or {}).get(
                    int(broker_account["broker_account_id"])
                ),
            )
            summary.runs.append(result)
            summary.accounts += 1
            summary.activities_fetched += int(result.get("activitiesFetched") or 0)
            summary.events_appended += int(result.get("eventsAppended") or 0)
            summary.positions_fetched += int(result.get("positionsFetched") or 0)
            summary.holdings_written += int(result.get("holdingsWritten") or 0)
            summary.cash_rows += int(result.get("cashRows") or 0)
            if result["status"] != "completed":
                summary.status = "partial"
    finally:
        if own_client:
            client.close()

    if summary.errors:
        summary.status = "partial"
    return summary.as_dict()
