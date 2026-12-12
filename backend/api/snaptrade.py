"""SnapTrade connection endpoints (design §5, §12, §15).

Personal-key mode only in this slice: every connection belongs to the single
configured owner, and no ``registerUser`` call is made. Commercial mode is
guarded rather than half-implemented — ``resolve_owner_user_id`` raises.

The callback route is intentionally unauthenticated: the vendor redirects the
user's *browser* to it, which carries no bearer token. The signed ``st`` token
that this backend put in ``customRedirect`` is the only trust anchor, and it is
verified before the vendor API is read.
"""
from __future__ import annotations

import hashlib
import logging
import statistics
import urllib.parse
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from config import settings
from database import supabase
from dependencies import get_current_user_dep, limiter
from infrastructure.repositories.supabase_repository import SupabaseUserRepository
from services.snaptrade import jobs as snaptrade_jobs
from services.snaptrade.client import (
    SnapTradeAuthError,
    SnapTradeClient,
    SnapTradeError,
)
from services.snaptrade.state import StateError, create_state, verify_state
from services.snaptrade.sync import (
    SnapTradeConfigError,
    map_snaptrade_accounts,
    resolve_owner_user_id,
)
from services.snaptrade.webhook import (
    REASON_OK,
    canonical_payload,
    parse_event_timestamp,
    verify_webhook,
)

router = APIRouter()
logger = logging.getLogger(__name__)

PORTAL_TTL_SECONDS = 300

PORTFOLIO_TRIGGERS = {
    "ACCOUNT_TRANSACTIONS_INITIAL_UPDATE",
    "ACCOUNT_TRANSACTIONS_UPDATED",
    "ACCOUNT_HOLDINGS_UPDATED",
}


# ============================================================================
# SCHEMAS (design §15.1)
# ============================================================================


class SnapTradeConnectRequest(BaseModel):
    # No redirect_uri: the return URL is configuration, so a client cannot
    # redirect the portal (and the signed state) to an arbitrary host.
    reconnect_authorization_id: str | None = Field(
        default=None,
        description=(
            "Existing SnapTrade authorization id to reconnect. When omitted, the "
            "portal creates a new connection. Must be a UUID-shaped id the vendor "
            "recognises; this backend does not guess it."
        ),
    )
    broker: str | None = Field(
        default=None,
        description=(
            "Optional brokerage pre-selection, mapped to the vendor's own "
            "POST /snapTrade/login `broker` body field. Used for deep links "
            "into one institution (and for sandbox verification)."
        ),
    )


class SnapTradeConnectResponse(BaseModel):
    success: bool
    redirect_uri: str | None = None
    session_id: str | None = None
    expires_at: datetime | None = None
    error: str | None = None


class SnapTradeAccountSync(BaseModel):
    """Live state of the account's most relevant sync run.

    The client shows this while a run is ``pending``/``running`` so progress is
    observable during a multi-page vendor read, and surfaces the terminal
    outcome (including a failure) afterwards.
    """

    sync_run_id: int
    status: Literal["pending", "running", "completed", "partial", "failed"]
    trigger: Literal["initial", "webhook", "scheduled", "manual"]
    phase: str | None = None
    activities_fetched: int = 0
    activities_total: int | None = None
    events_appended: int = 0
    positions_fetched: int = 0
    holdings_written: int = 0
    started_at: datetime
    completed_at: datetime | None = None
    error_message: str | None = None


class SnapTradeAccountSummary(BaseModel):
    account_id: int
    display_name: str | None = None
    masked_number: str | None = None
    position_authority: bool
    last_activities_sync: datetime | None = None
    last_positions_sync: datetime | None = None
    sync: SnapTradeAccountSync | None = None
    # Median wall-clock duration of this account's recent successful runs. The
    # client uses it as a fallback estimate while a run is active: an incremental
    # vendor window is normally a single page, so `activities_total` equals
    # `activities_fetched` and a rate-based estimate has nothing left to project.
    typical_sync_seconds: int | None = None


class SnapTradeConnectionSummary(BaseModel):
    connection_id: int
    institution_name: str | None = None
    status: Literal["active", "degraded", "revoked", "superseded", "error"]
    accounts: list[SnapTradeAccountSummary]
    last_synced_at: datetime | None = None


class SnapTradeConnectionsResponse(BaseModel):
    connections: list[SnapTradeConnectionSummary]
    warnings: list[str] = []


class SnapTradeSyncRequestResponse(BaseModel):
    success: bool
    sync_run_id: int | None = None
    sync_run_ids: list[int] = []
    enqueued: int = 0
    coalesced: int = 0


class SnapTradeSyncStatusResponse(BaseModel):
    sync_run_id: int
    status: Literal["pending", "running", "completed", "partial", "failed"]
    trigger: Literal["initial", "webhook", "scheduled", "manual"]
    phase: str | None = None
    activities_fetched: int
    activities_total: int | None = None
    events_appended: int
    positions_fetched: int
    holdings_written: int
    unsupported_types: list[dict[str, Any]]
    warnings: list[Any]
    stale_upstream: bool
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# HELPERS
# ============================================================================


def _resolve_db_user_id(auth_id: str) -> int:
    user = SupabaseUserRepository(client=supabase).find_by_firebase_uid(auth_id)
    if not user:
        raise HTTPException(status_code=403, detail="User not found.")
    return user["user_id"]


def _require_enabled() -> None:
    if not settings.SNAPTRADE_ENABLED:
        raise HTTPException(status_code=404, detail="SnapTrade integration is not enabled")


def _owner_guard(db_user_id: int) -> int:
    """Personal mode: the authenticated user must be the configured owner."""
    try:
        owner = resolve_owner_user_id()
    except SnapTradeConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if db_user_id != owner:
        raise HTTPException(
            status_code=403,
            detail="SnapTrade is configured for a single owner in personal mode",
        )
    return owner


def _signing_key() -> str:
    key = settings.snaptrade_consumer_key
    if not key:
        raise HTTPException(status_code=503, detail="SnapTrade consumer key is not configured")
    return key


def _client() -> SnapTradeClient:
    try:
        return SnapTradeClient()
    except SnapTradeAuthError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _client_error(exc: SnapTradeError) -> HTTPException:
    logger.warning("SnapTrade upstream call failed: %s", exc)
    return HTTPException(status_code=502, detail=f"SnapTrade upstream error: {exc}")


def _callback_url(state_token: str) -> str:
    """Append ``st`` to the configured callback without disturbing its query."""
    parts = urllib.parse.urlsplit(settings.SNAPTRADE_REDIRECT_URI)
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    query.append(("st", state_token))
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), parts.fragment)
    )


def _wants_json(request: Request) -> bool:
    # Scripts/tests ask for JSON explicitly; browsers navigating back from the
    # portal get a redirect into the web app (server-authoritative completion).
    if request.query_params.get("format") == "json":
        return True
    accept = (request.headers.get("accept") or "").lower()
    return "application/json" in accept and "text/html" not in accept


def _app_redirect(params: dict[str, str]) -> RedirectResponse:
    base = (settings.SNAPTRADE_WEB_APP_URL or "http://localhost:3000").rstrip("/")
    target = f"{base}/portfolio"
    query = {"tab": "connections", **{k: v for k, v in params.items() if v is not None}}
    return RedirectResponse(
        url=f"{target}?{urllib.parse.urlencode(query)}", status_code=302
    )


def _owned_connection(connection_id: int, db_user_id: int) -> dict[str, Any]:
    """Fetch a connection, 404ing on foreign ids so existence is not leaked."""
    res = (
        supabase.table("portfolio_brokerage_connections")
        .select("*")
        .eq("connection_id", connection_id)
        .limit(1)
        .execute()
    )
    if not res.data or int(res.data[0]["user_id"]) != db_user_id:
        raise HTTPException(status_code=404, detail="Connection not found")
    return res.data[0]


ACTIVE_RUN_STATUSES = ("pending", "running")
SUCCESSFUL_RUN_STATUSES = ("completed", "partial")
RUNS_WINDOW = 1000
TYPICAL_RUN_SAMPLE = 5

_SYNC_RUN_FIELDS = (
    "sync_run_id, broker_account_id, status, trigger, phase, started_at, "
    "completed_at, activities_fetched, activities_total, events_appended, "
    "positions_fetched, holdings_written, error_message"
)


def _median_run_seconds(
    rows: list[dict[str, Any]], *, sample: int = TYPICAL_RUN_SAMPLE
) -> int | None:
    """Median duration of an account's newest successful runs, in seconds.

    Rows arrive newest-first. Only runs that actually finished are measured: a
    failed run's ``completed_at`` says when it gave up, not how long a healthy
    sync takes, and using it would shrink the estimate after every failure.
    """
    durations: list[float] = []
    for row in rows:
        if row.get("status") not in SUCCESSFUL_RUN_STATUSES:
            continue
        started = _parse_ts(row.get("started_at"))
        completed = _parse_ts(row.get("completed_at"))
        if started is None or completed is None or completed < started:
            continue
        durations.append((completed - started).total_seconds())
        if len(durations) >= sample:
            break
    if not durations:
        return None
    return max(1, round(statistics.median(durations)))


def _runs_by_account(
    broker_account_ids: list[int],
) -> dict[int, dict[str, dict[str, Any] | None]]:
    """Classify each account's latest, active and last-successful sync run.

    Ordered by ``started_at`` descending once, then bucketed: the first row wins
    for each bucket. A connection can have at most one active run per account
    (the jobs unique index guarantees it), but listing them explicitly means a
    stale row can never hide the run the user is watching.
    """
    if not broker_account_ids:
        return {}
    res = (
        supabase.table("portfolio_sync_runs")
        .select(_SYNC_RUN_FIELDS)
        .in_("broker_account_id", broker_account_ids)
        .order("started_at", desc=True)
        # Bounded so a long-lived account cannot return an unbounded history:
        # newest-first means the active run and the last success are always in
        # the window, and older rows only matter for a dormant account that has
        # no active run anyway.
        .limit(RUNS_WINDOW)
        .execute()
    )
    buckets: dict[int, dict[str, dict[str, Any] | None]] = {}
    successful_rows: dict[int, list[dict[str, Any]]] = {}
    for row in res.data or []:
        account_key = int(row["broker_account_id"])
        bucket = buckets.setdefault(
            account_key,
            {"active": None, "latest": None, "last_success": None, "typical": None},
        )
        if bucket["latest"] is None:
            bucket["latest"] = row
        if row["status"] in ACTIVE_RUN_STATUSES and bucket["active"] is None:
            bucket["active"] = row
        if row["status"] in SUCCESSFUL_RUN_STATUSES:
            if bucket["last_success"] is None:
                bucket["last_success"] = row
            successful_rows.setdefault(account_key, []).append(row)
    for account_key, bucket in buckets.items():
        bucket["typical"] = _median_run_seconds(successful_rows.get(account_key, []))
    return buckets


def _sync_summary(row: dict[str, Any] | None) -> SnapTradeAccountSync | None:
    if not row:
        return None
    started_at = _parse_ts(row.get("started_at"))
    if started_at is None:
        return None
    return SnapTradeAccountSync(
        sync_run_id=int(row["sync_run_id"]),
        status=row["status"],
        trigger=row["trigger"],
        phase=row.get("phase"),
        activities_fetched=int(row.get("activities_fetched") or 0),
        activities_total=(
            int(row["activities_total"]) if row.get("activities_total") is not None else None
        ),
        events_appended=int(row.get("events_appended") or 0),
        positions_fetched=int(row.get("positions_fetched") or 0),
        holdings_written=int(row.get("holdings_written") or 0),
        started_at=started_at,
        completed_at=_parse_ts(row.get("completed_at")),
        error_message=row.get("error_message"),
    )


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _enqueue_initial_syncs(accounts: list[dict[str, Any]], *, trigger: str) -> dict[str, Any]:
    """Create a pending run per account and enqueue its job (design §5 step 5)."""
    delay = int(settings.SNAPTRADE_INITIAL_SYNC_DELAY_SECONDS)
    not_before = (
        (datetime.now(UTC) + timedelta(seconds=delay)).isoformat() if delay > 0 else None
    )
    run_ids: list[int] = []
    coalesced = 0
    for entry in accounts:
        broker_account_id = int(entry["broker_account"]["broker_account_id"])
        sync_run_id = snaptrade_jobs.create_pending_run(broker_account_id, trigger)
        outcome = snaptrade_jobs.enqueue_snaptrade_sync(
            broker_account_id=broker_account_id,
            trigger=trigger,
            reason="initial_sync",
            sync_run_id=sync_run_id,
            not_before=not_before,
        )
        if outcome.run_claimed:
            run_ids.append(sync_run_id)
        else:
            snaptrade_jobs.discard_pending_run(sync_run_id)
            coalesced += 1
    return {"sync_run_ids": run_ids, "coalesced": coalesced}


def _portal_session(
    db_user_id: int, reconnect: str | None, broker: str | None
) -> SnapTradeConnectResponse:
    """Mint signed state and create a vendor portal session."""
    state_token = create_state(
        db_user_id, signing_key=_signing_key(), ttl_seconds=PORTAL_TTL_SECONDS
    )
    callback_url = _callback_url(state_token)

    client = _client()
    try:
        login = client.login_link(
            callback_url,
            broker=broker,
            reconnect=reconnect,
        )
    except SnapTradeError as exc:
        return SnapTradeConnectResponse(success=False, error=str(exc))
    finally:
        client.close()

    redirect_uri = (login or {}).get("redirectURI")
    if not redirect_uri:
        return SnapTradeConnectResponse(
            success=False, error="SnapTrade login response carried no redirectURI"
        )
    return SnapTradeConnectResponse(
        success=True,
        redirect_uri=redirect_uri,
        session_id=(login or {}).get("sessionId"),
        expires_at=datetime.now(UTC) + timedelta(seconds=PORTAL_TTL_SECONDS),
    )


# ============================================================================
# CONNECT
# ============================================================================


@router.post(
    "/portfolio/snaptrade/connect",
    tags=["SnapTrade"],
    status_code=200,
    response_model=SnapTradeConnectResponse,
)
@limiter.limit("3/minute")
async def connect(
    request: Request,
    body: SnapTradeConnectRequest | None = None,
    user: dict = Depends(get_current_user_dep),
) -> SnapTradeConnectResponse:
    _require_enabled()
    db_user_id = _resolve_db_user_id(user["sub"])
    _owner_guard(db_user_id)

    request_body = body or SnapTradeConnectRequest()
    reconnect = request_body.reconnect_authorization_id
    if reconnect:
        owned = (
            supabase.table("portfolio_brokerage_connections")
            .select("connection_id")
            .eq("user_id", db_user_id)
            .eq("snaptrade_authorization_id", reconnect)
            .limit(1)
            .execute()
        )
        if not owned.data:
            raise HTTPException(status_code=404, detail="Connection not found for reconnect")

    return _portal_session(db_user_id, reconnect, request_body.broker)


@router.post(
    "/portfolio/snaptrade/connections/{connection_id}/reconnect",
    tags=["SnapTrade"],
    status_code=200,
    response_model=SnapTradeConnectResponse,
)
@limiter.limit("3/minute")
async def reconnect_connection(
    request: Request,
    connection_id: int,
    user: dict = Depends(get_current_user_dep),
) -> SnapTradeConnectResponse:
    """Open the vendor portal in update mode for an existing connection.

    The vendor authorization id is resolved server-side from the owned row, so
    the browser never has to hold (or be trusted with) it.
    """
    _require_enabled()
    db_user_id = _resolve_db_user_id(user["sub"])
    _owner_guard(db_user_id)
    connection = _owned_connection(connection_id, db_user_id)

    status = connection.get("status")
    if status in {"revoked", "superseded"}:
        raise HTTPException(
            status_code=409,
            detail=f"Connection is {status}; start a new connection instead",
        )

    authorization_id = connection.get("snaptrade_authorization_id")
    if not authorization_id:
        raise HTTPException(status_code=409, detail="Connection has no authorization id")

    return _portal_session(db_user_id, str(authorization_id), None)


@router.get("/portfolio/snaptrade/callback", tags=["SnapTrade"], status_code=200)
@limiter.limit("30/minute")
async def callback(
    request: Request,
    st: str | None = Query(default=None),
    status: str | None = Query(default=None),
    connection_id: str | None = Query(default=None),
    status_code: str | None = Query(default=None),
    error_code: str | None = Query(default=None),
) -> Any:
    """Portal return URL. Unauthenticated; trust comes from the signed ``st``."""
    _require_enabled()
    try:
        state = verify_state(st, signing_key=_signing_key())
    except StateError as exc:
        logger.warning("SnapTrade callback rejected: %s", exc)
        if _wants_json(request):
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _app_redirect({"snaptrade": "error", "reason": str(exc)})

    owner = _owner_guard(int(state["uid"]))
    normalised_status = (status or "").upper()

    if normalised_status == "SUCCESS":
        client = _client()
        try:
            authorizations = {a["id"] for a in client.authorizations()}
            # The query's connection_id is a log correlation id only: it is
            # trusted for filtering after the vendor list confirms it exists.
            authorization_id = connection_id if connection_id in authorizations else None
            mapping = map_snaptrade_accounts(
                owner=owner, client=client, authorization_id=authorization_id
            )
        except SnapTradeError as exc:
            raise _client_error(exc) from exc
        finally:
            client.close()

        if connection_id and authorization_id is None:
            mapping["warnings"].append(
                f"callback connection_id {connection_id} is not a known authorization; "
                "mapped every account returned by the API"
            )

        queued = _enqueue_initial_syncs(mapping["accounts"], trigger="initial")
        payload = {
            "success": True,
            "status": normalised_status,
            "connection_id": connection_id,
            "accounts": [
                {
                    "account_id": entry["account_id"],
                    "display_name": entry["broker_account"].get("display_name"),
                }
                for entry in mapping["accounts"]
            ],
            "sync_run_ids": queued["sync_run_ids"],
            "coalesced": queued["coalesced"],
            "warnings": mapping["warnings"],
        }
        if _wants_json(request):
            return payload
        params = {
            "snaptrade": "connected",
            "accounts": str(len(payload["accounts"])),
            "runs": ",".join(str(r) for r in payload["sync_run_ids"]),
        }
        if connection_id:
            params["connection_id"] = str(connection_id)
        return _app_redirect(params)

    # ERROR / ABANDONED: no rows are created; the UI shows the vendor codes.
    logger.info(
        "SnapTrade portal returned status=%s status_code=%s error_code=%s",
        normalised_status or "MISSING",
        status_code,
        error_code,
    )
    payload = {
        "success": False,
        "status": normalised_status or "UNKNOWN",
        "status_code": status_code,
        "error_code": error_code,
        "accounts": [],
        "sync_run_ids": [],
        "warnings": [],
    }
    if _wants_json(request):
        return payload
    return _app_redirect(
        {
            "snaptrade": normalised_status.lower() or "unknown",
            "status_code": str(status_code or ""),
            "error_code": str(error_code or ""),
        }
    )


# ============================================================================
# CONNECTIONS
# ============================================================================


@router.get(
    "/portfolio/snaptrade/connections",
    tags=["SnapTrade"],
    status_code=200,
    response_model=SnapTradeConnectionsResponse,
)
@limiter.limit("30/minute")
async def list_connections(
    request: Request,
    user: dict = Depends(get_current_user_dep),
) -> SnapTradeConnectionsResponse:
    _require_enabled()
    db_user_id = _resolve_db_user_id(user["sub"])

    connections = (
        supabase.table("portfolio_brokerage_connections")
        .select("*")
        .eq("user_id", db_user_id)
        .order("created_at", desc=True)
        .execute()
    ).data or []
    if not connections:
        return SnapTradeConnectionsResponse(connections=[])

    connection_ids = [int(row["connection_id"]) for row in connections]
    accounts = (
        supabase.table("portfolio_broker_accounts")
        .select("*")
        .in_("connection_id", connection_ids)
        .execute()
    ).data or []
    runs = _runs_by_account([int(a["broker_account_id"]) for a in accounts])

    by_connection: dict[int, list[dict[str, Any]]] = {}
    for row in accounts:
        by_connection.setdefault(int(row["connection_id"]), []).append(row)

    summaries: list[SnapTradeConnectionSummary] = []
    for connection in connections:
        rows = by_connection.get(int(connection["connection_id"]), [])
        account_summaries: list[SnapTradeAccountSummary] = []
        successful_completions: list[datetime] = []
        for row in rows:
            bucket = runs.get(int(row["broker_account_id"]), {})
            # While a run is active it is the state the user cares about; once
            # it finishes, the latest terminal row (including a failure) is.
            sync_row = (bucket.get("active") or bucket.get("latest")) if bucket else None
            last_success = bucket.get("last_success") if bucket else None
            completed_at = _parse_ts(last_success.get("completed_at")) if last_success else None
            if completed_at is not None:
                successful_completions.append(completed_at)
            account_summaries.append(
                SnapTradeAccountSummary(
                    account_id=int(row["account_id"]),
                    display_name=row.get("display_name"),
                    masked_number=row.get("masked_number"),
                    position_authority=bool(row.get("position_authority")),
                    last_activities_sync=_parse_ts(row.get("activities_cursor")),
                    last_positions_sync=_parse_ts(row.get("positions_synced_at")),
                    sync=_sync_summary(sync_row),
                    typical_sync_seconds=bucket.get("typical") if bucket else None,
                )
            )
        summaries.append(
            SnapTradeConnectionSummary(
                connection_id=int(connection["connection_id"]),
                institution_name=connection.get("institution_name"),
                status=connection.get("status") or "active",
                accounts=account_summaries,
                # Only a run that actually imported counts as synced: a failed
                # run's completed_at is not a successful sync timestamp.
                last_synced_at=max(successful_completions, default=None),
            )
        )
    return SnapTradeConnectionsResponse(connections=summaries)


@router.post(
    "/portfolio/snaptrade/connections/{connection_id}/sync",
    tags=["SnapTrade"],
    status_code=200,
    response_model=SnapTradeSyncRequestResponse,
)
@limiter.limit("3/minute")
async def sync_connection(
    request: Request,
    connection_id: int,
    user: dict = Depends(get_current_user_dep),
) -> SnapTradeSyncRequestResponse:
    _require_enabled()
    db_user_id = _resolve_db_user_id(user["sub"])
    connection = _owned_connection(connection_id, db_user_id)
    if connection.get("status") in {"revoked", "superseded"}:
        raise HTTPException(
            status_code=409,
            detail=f"Connection is {connection.get('status')}",
        )

    accounts = (
        supabase.table("portfolio_broker_accounts")
        .select("broker_account_id, account_status")
        .eq("connection_id", connection_id)
        .execute()
    ).data or []
    if not accounts:
        raise HTTPException(status_code=409, detail="Connection has no mapped accounts")

    run_ids: list[int] = []
    coalesced = 0
    for row in accounts:
        if row.get("account_status") in {"closed", "archived"}:
            continue
        broker_account_id = int(row["broker_account_id"])
        sync_run_id = snaptrade_jobs.create_pending_run(broker_account_id, "manual")
        outcome = snaptrade_jobs.enqueue_snaptrade_sync(
            broker_account_id=broker_account_id,
            trigger="manual",
            reason="user_request",
            sync_run_id=sync_run_id,
            priority=70,
        )
        if outcome.run_claimed:
            run_ids.append(sync_run_id)
        else:
            snaptrade_jobs.discard_pending_run(sync_run_id)
            coalesced += 1

    return SnapTradeSyncRequestResponse(
        success=True,
        sync_run_id=run_ids[0] if run_ids else None,
        sync_run_ids=run_ids,
        enqueued=len(run_ids),
        coalesced=coalesced,
    )


@router.delete(
    "/portfolio/snaptrade/connections/{connection_id}", tags=["SnapTrade"], status_code=200
)
@limiter.limit("3/minute")
async def revoke_connection(
    request: Request,
    connection_id: int,
    user: dict = Depends(get_current_user_dep),
) -> dict[str, Any]:
    """Mark revoked locally, cancel queued jobs, then revoke upstream.

    History is never deleted: the event log is the account's performance
    history (design §5 step 6). If the vendor call fails the local revocation
    still stands and the response says ``vendor_revoked: false`` — a silent
    success there would leave the connection alive upstream while this system
    reported it gone.
    """
    _require_enabled()
    db_user_id = _resolve_db_user_id(user["sub"])
    connection = _owned_connection(connection_id, db_user_id)

    supabase.table("portfolio_brokerage_connections").update(
        {"status": "revoked", "updated_at": datetime.now(UTC).isoformat()}
    ).eq("connection_id", connection_id).execute()
    supabase.table("portfolio_broker_accounts").update(
        {"account_status": "archived", "updated_at": datetime.now(UTC).isoformat()}
    ).eq("connection_id", connection_id).execute()

    accounts = (
        supabase.table("portfolio_broker_accounts")
        .select("broker_account_id")
        .eq("connection_id", connection_id)
        .execute()
    ).data or []
    cancelled = sum(
        snaptrade_jobs.cancel_pending_jobs(int(row["broker_account_id"])) for row in accounts
    )

    authorization_id = connection.get("snaptrade_authorization_id")
    vendor_revoked = False
    vendor_error: str | None = None
    if authorization_id:
        client = _client()
        try:
            client.remove_authorization(authorization_id)
            vendor_revoked = True
        except SnapTradeError as exc:
            vendor_error = str(exc)
            logger.warning(
                "Local revocation of connection %s succeeded but upstream revocation failed: %s",
                connection_id,
                exc,
            )
        finally:
            client.close()

    return {
        "success": True,
        "connection_id": connection_id,
        "status": "revoked",
        "vendor_revoked": vendor_revoked,
        "vendor_error": vendor_error,
        "cancelled_jobs": cancelled,
    }


@router.get(
    "/portfolio/snaptrade/sync/{sync_run_id}",
    tags=["SnapTrade"],
    status_code=200,
    response_model=SnapTradeSyncStatusResponse,
)
@limiter.limit("30/minute")
async def sync_status(
    request: Request,
    sync_run_id: int,
    user: dict = Depends(get_current_user_dep),
) -> SnapTradeSyncStatusResponse:
    _require_enabled()
    db_user_id = _resolve_db_user_id(user["sub"])

    runs = (
        supabase.table("portfolio_sync_runs")
        .select("*")
        .eq("sync_run_id", sync_run_id)
        .limit(1)
        .execute()
    ).data or []
    if not runs:
        raise HTTPException(status_code=404, detail="Sync run not found")
    run = runs[0]

    broker = (
        supabase.table("portfolio_broker_accounts")
        .select("connection_id")
        .eq("broker_account_id", run["broker_account_id"])
        .limit(1)
        .execute()
    ).data or []
    if not broker:
        raise HTTPException(status_code=404, detail="Sync run not found")
    _owned_connection(int(broker[0]["connection_id"]), db_user_id)

    return SnapTradeSyncStatusResponse(
        sync_run_id=int(run["sync_run_id"]),
        status=run["status"],
        trigger=run["trigger"],
        phase=run.get("phase"),
        activities_fetched=int(run.get("activities_fetched") or 0),
        activities_total=(
            int(run["activities_total"]) if run.get("activities_total") is not None else None
        ),
        events_appended=int(run.get("events_appended") or 0),
        positions_fetched=int(run.get("positions_fetched") or 0),
        holdings_written=int(run.get("holdings_written") or 0),
        unsupported_types=run.get("unsupported_types") or [],
        warnings=run.get("warnings") or [],
        stale_upstream=bool(run.get("stale_upstream")),
        error_message=run.get("error_message"),
        started_at=run["started_at"],
        completed_at=run.get("completed_at"),
    )


# ============================================================================
# WEBHOOK (design §12)
# ============================================================================


def _webhook_keys() -> list[str]:
    """Ordered keyring: current key, then an unexpired previous key (R-13)."""
    keys: list[str] = []
    current = settings.snaptrade_consumer_key
    if current:
        keys.append(current)
    previous = settings.SNAPTRADE_CONSUMER_KEY_PREVIOUS
    expires = settings.SNAPTRADE_CONSUMER_KEY_PREVIOUS_EXPIRES_AT
    if previous and expires:
        expires_at = expires if expires.tzinfo else expires.replace(tzinfo=UTC)
        if datetime.now(UTC) < expires_at:
            keys.append(previous)
    return keys


def _inactive_connection_ids(connection_ids: set[int]) -> set[int]:
    """Connections whose accounts must not be driven by webhooks any more."""
    if not connection_ids:
        return set()
    rows = (
        supabase.table("portfolio_brokerage_connections")
        .select("connection_id, status")
        .in_("connection_id", sorted(connection_ids))
        .execute()
    ).data or []
    return {
        int(row["connection_id"])
        for row in rows
        if row.get("status") in {"revoked", "superseded"}
    }


def _mapped_broker_accounts(normalised: dict[str, Any]) -> list[dict[str, Any]]:
    account_id = normalised.get("account_id")
    if account_id:
        rows = (
            supabase.table("portfolio_broker_accounts")
            .select("broker_account_id, connection_id, snaptrade_account_id, account_status")
            .eq("snaptrade_account_id", account_id)
            .execute()
        ).data or []
    else:
        authorization_id = normalised.get("authorization_id")
        if not authorization_id:
            return []
        connections = (
            supabase.table("portfolio_brokerage_connections")
            .select("connection_id")
            .eq("snaptrade_authorization_id", authorization_id)
            .execute()
        ).data or []
        if not connections:
            return []
        rows = (
            supabase.table("portfolio_broker_accounts")
            .select("broker_account_id, connection_id, snaptrade_account_id, account_status")
            .in_("connection_id", [int(row["connection_id"]) for row in connections])
            .execute()
        ).data or []

    # A superseded or revoked link is not authoritative: its webhooks must not
    # resync (or re-bind) accounts that now belong to the newer connection.
    inactive = _inactive_connection_ids({int(row["connection_id"]) for row in rows})
    return [row for row in rows if int(row["connection_id"]) not in inactive]


def _dispatch_webhook(normalised: dict[str, Any]) -> dict[str, Any]:
    event_type = normalised["event_type"]
    authorization_id = normalised.get("authorization_id")

    if authorization_id:
        supabase.table("portfolio_brokerage_connections").update(
            {"last_webhook_at": datetime.now(UTC).isoformat()}
        ).eq("snaptrade_authorization_id", authorization_id).execute()

    if event_type == "ACCOUNT_REMOVED":
        accounts = _mapped_broker_accounts(normalised)
        for row in accounts:
            supabase.table("portfolio_broker_accounts").update(
                {"account_status": "archived", "updated_at": datetime.now(UTC).isoformat()}
            ).eq("broker_account_id", row["broker_account_id"]).execute()
            snaptrade_jobs.cancel_pending_jobs(int(row["broker_account_id"]))
        return {"event_type": event_type, "archived": len(accounts)}

    if event_type in PORTFOLIO_TRIGGERS:
        accounts = _mapped_broker_accounts(normalised)
        run_ids: list[int] = []
        for row in accounts:
            if row.get("account_status") in {"closed", "archived"}:
                continue
            broker_account_id = int(row["broker_account_id"])
            sync_run_id = snaptrade_jobs.create_pending_run(broker_account_id, "webhook")
            outcome = snaptrade_jobs.enqueue_snaptrade_sync(
                broker_account_id=broker_account_id,
                trigger="webhook",
                reason=event_type.lower(),
                sync_run_id=sync_run_id,
            )
            if outcome.run_claimed:
                run_ids.append(sync_run_id)
            else:
                snaptrade_jobs.discard_pending_run(sync_run_id)
        return {"event_type": event_type, "sync_run_ids": run_ids, "accounts": len(accounts)}

    if event_type == "CONNECTION_DELETED":
        # The vendor deletion is asynchronous: this webhook is the only
        # confirmation that the upstream connection is actually gone. Local
        # history is never touched (§5 step 6); only the live-state flags move.
        accounts = _mapped_broker_accounts(normalised)
        for row in accounts:
            supabase.table("portfolio_broker_accounts").update(
                {"account_status": "archived", "updated_at": datetime.now(UTC).isoformat()}
            ).eq("broker_account_id", row["broker_account_id"]).execute()
            snaptrade_jobs.cancel_pending_jobs(int(row["broker_account_id"]))
        if authorization_id:
            supabase.table("portfolio_brokerage_connections").update(
                {"status": "revoked", "updated_at": datetime.now(UTC).isoformat()}
            ).eq("snaptrade_authorization_id", str(authorization_id)).execute()
        return {"event_type": event_type, "archived": len(accounts)}

    if event_type == "CONNECTION_ADDED":
        if not authorization_id:
            logger.warning("CONNECTION_ADDED without brokerageAuthorizationId; ignored")
            return {"event_type": event_type, "ignored": "missing_authorization_id"}
        outcome = snaptrade_jobs.enqueue_connection_refresh(
            authorization_id=str(authorization_id)
        )
        return {"event_type": event_type, "enqueue": outcome.status}

    if event_type == "CONNECTION_UPDATED":
        accounts = _mapped_broker_accounts(normalised)
        run_ids: list[int] = []
        for row in accounts:
            broker_account_id = int(row["broker_account_id"])
            sync_run_id = snaptrade_jobs.create_pending_run(broker_account_id, "webhook")
            outcome = snaptrade_jobs.enqueue_snaptrade_sync(
                broker_account_id=broker_account_id,
                trigger="webhook",
                reason="connection_updated",
                sync_run_id=sync_run_id,
            )
            if outcome.run_claimed:
                run_ids.append(sync_run_id)
            else:
                snaptrade_jobs.discard_pending_run(sync_run_id)
        if not accounts and authorization_id:
            outcome = snaptrade_jobs.enqueue_connection_refresh(
                authorization_id=str(authorization_id), reason="connection_updated"
            )
            return {"event_type": event_type, "enqueue": outcome.status}
        # The worker re-reads the authorization before syncing and marks the
        # connection degraded instead of hammering a dead brokerage (§12.3).
        return {"event_type": event_type, "sync_run_ids": run_ids, "accounts": len(accounts)}

    if event_type == "TRADE_DETECTION":
        return {"event_type": event_type, "unsupported_event": True}

    # CONNECTION_ATTEMPTED, USER_REGISTERED and any future type: acknowledged.
    return {"event_type": event_type, "acknowledged": True}


@router.post("/webhooks/snaptrade", tags=["SnapTrade"], status_code=200)
@limiter.limit("60/minute")
async def snaptrade_webhook(request: Request) -> JSONResponse:
    """Unauthenticated but HMAC-verified; every outcome is HTTP 200 (§12.1)."""
    raw = await request.body()
    keys = _webhook_keys()
    if not keys:
        logger.error("SnapTrade webhook received but no consumer key is configured")
        return JSONResponse({"received": True, "reason": "not_configured"}, status_code=200)

    verified = None
    for key in keys:
        verified = verify_webhook(
            raw,
            request.headers.get("signature"),
            key,
            tolerance_seconds=settings.SNAPTRADE_WEBHOOK_TOLERANCE_SECONDS,
            expected_client_id=settings.SNAPTRADE_CLIENT_ID,
        )
        if verified.ok:
            break

    assert verified is not None
    if not verified.ok:
        logger.warning("SnapTrade webhook rejected: %s", verified.reason)
        return JSONResponse({"received": True, "reason": verified.reason}, status_code=200)

    payload = verified.payload or {}
    normalised = payload["_normalised"]

    try:
        event_ts = parse_event_timestamp(payload.get("eventTimestamp"))
        delivery = {
            "webhook_id": normalised["webhook_id"],
            "event_type": normalised["event_type"],
            "account_id": normalised.get("account_id"),
            "event_ts": event_ts.isoformat(),
            "payload_hash": verified.payload_hash
            or hashlib.sha256(canonical_payload(payload)).hexdigest(),
        }
        inserted = (
            supabase.table("portfolio_webhook_deliveries")
            .upsert(delivery, on_conflict="webhook_id", ignore_duplicates=True)
            .execute()
        )
        if not inserted.data:
            logger.info("Duplicate SnapTrade webhook %s ignored", normalised["webhook_id"])
            return JSONResponse({"received": True, "reason": "duplicate"}, status_code=200)
    except Exception as exc:
        logger.exception("SnapTrade webhook bookkeeping failed: %s", exc)
        return JSONResponse({"received": True, "reason": "bookkeeping_error"}, status_code=200)

    try:
        outcome = _dispatch_webhook(normalised)
    except Exception as exc:
        logger.exception("SnapTrade webhook dispatch failed: %s", exc)
        return JSONResponse(
            {"received": True, "reason": "dispatch_error", "event_type": normalised["event_type"]},
            status_code=200,
        )

    return JSONResponse(
        {"received": True, "reason": REASON_OK, "schema": verified.schema, **outcome},
        status_code=200,
    )
