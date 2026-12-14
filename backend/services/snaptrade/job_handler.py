"""Job handlers for SnapTrade work (design §12.2, §13).

Two job types, both executed in the worker process:

``snaptrade_sync``
    Executes the ``pending`` run the enqueuer already persisted, so
    ``GET /portfolio/snaptrade/sync/{run_id}`` always has a row to report
    against. A job without a run id (inserted by hand) creates one here instead
    of silently doing nothing.

``snaptrade_connection_refresh``
    Maps a newly added connection and fans out per-account initial syncs. This
    is the ``CONNECTION_ADDED`` path when the browser callback never fired.

The HTTP client is synchronous, so each entry point is split: an ``async``
handler the engine awaits and a synchronous body it runs in a worker thread.
Blocking the event loop for a multi-page vendor read would stall every other
job in the pool.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from database import supabase
from services.snaptrade.client import SnapTradeClient
from services.snaptrade.jobs import (
    create_pending_run,
    discard_pending_run,
    enqueue_snaptrade_sync,
)
from services.snaptrade.sync import (
    SnapTradeOwnershipError,
    execute_sync_run,
    map_snaptrade_accounts,
    refresh_connection_status,
    resolve_owner_user_id,
)

logger = logging.getLogger(__name__)


def _fail_run(sync_run_id: int, error: str) -> None:
    supabase.table("portfolio_sync_runs").update(
        {
            "status": "failed",
            "error_message": error[:500],
            "completed_at": datetime.now(UTC).isoformat(),
        }
    ).eq("sync_run_id", sync_run_id).execute()


def _connection_id_for_broker_account(broker_account_id: int) -> int | None:
    res = (
        supabase.table("portfolio_broker_accounts")
        .select("connection_id")
        .eq("broker_account_id", broker_account_id)
        .limit(1)
        .execute()
    )
    return int(res.data[0]["connection_id"]) if res.data else None


def _run_sync(job: dict[str, Any]) -> dict[str, Any]:
    payload = job.get("payload") or {}
    broker_account_id = payload.get("broker_account_id")
    if not broker_account_id:
        raise ValueError("snaptrade_sync job payload is missing broker_account_id")

    trigger = str(payload.get("trigger") or "manual")
    sync_run_id = payload.get("sync_run_id")
    if not sync_run_id:
        sync_run_id = create_pending_run(int(broker_account_id), trigger)
    sync_run_id = int(sync_run_id)

    if payload.get("reason") == "connection_updated":
        connection_id = _connection_id_for_broker_account(int(broker_account_id))
        if connection_id is not None and refresh_connection_status(connection_id) == "degraded":
            _fail_run(sync_run_id, "connection_degraded")
            logger.warning(
                "Skipped sync run %s: connection %s is degraded upstream",
                sync_run_id,
                connection_id,
            )
            return {"sync_run_id": sync_run_id, "status": "failed", "error": "connection_degraded"}

    try:
        result = execute_sync_run(sync_run_id)
    except SnapTradeOwnershipError as exc:
        # Ownership is a scope decision, not a transient failure. Retrying can
        # never succeed, so record the run outcome and return a skipped result:
        # the job succeeds and the dead-letter queue stays meaningful.
        _fail_run(sync_run_id, str(exc))
        logger.warning(
            "Sync run %s skipped: broker account %s is outside the configured owner",
            sync_run_id, broker_account_id,
        )
        return {
            "sync_run_id": sync_run_id,
            "status": "skipped",
            "reason": "connection_belongs_to_another_user",
        }
    except Exception as exc:
        # The run row is persisted before the job so the API can poll it. A
        # failure *before* ``_sync_account`` starts (vendor account read, owner
        # check) escapes it and would leave the run "pending" forever while the
        # engine quietly retries the job. Record the failure, then re-raise so
        # the engine's retry/backoff policy still applies; a successful retry
        # calls ``_finish_sync_run`` and overwrites this row.
        _fail_run(sync_run_id, str(exc))
        raise
    logger.info(
        "SnapTrade sync run %s for broker account %s finished with status=%s",
        sync_run_id,
        broker_account_id,
        result.get("status"),
    )
    return {**result, "sync_run_id": sync_run_id, "job_id": job.get("id")}


def _connection_owner(authorization_id: str) -> int | None:
    """The app user that already owns this vendor authorization, if any."""
    res = (
        supabase.table("portfolio_brokerage_connections")
        .select("user_id")
        .eq("snaptrade_authorization_id", str(authorization_id))
        .limit(1)
        .execute()
    )
    return int(res.data[0]["user_id"]) if res.data else None


def _run_connection_refresh(job: dict[str, Any]) -> dict[str, Any]:
    payload = job.get("payload") or {}
    authorization_id = payload.get("authorization_id")
    if not authorization_id:
        raise ValueError("snaptrade_connection_refresh payload is missing authorization_id")

    owner = resolve_owner_user_id()
    # Fail closed on a link that belongs to somebody else. A refresh *creates*
    # accounts under `owner`, so without this check a webhook for another user's
    # authorization (a test account, after a data move) would rebind their
    # brokerage accounts into the configured Personal owner's portfolio. A brand
    # new authorization has no row yet and is legitimately the owner's own link.
    existing_owner = _connection_owner(str(authorization_id))
    if existing_owner is not None and existing_owner != owner:
        logger.warning(
            "Refusing to refresh authorization %s: it belongs to user %s, not the "
            "configured Personal owner %s",
            authorization_id,
            existing_owner,
            owner,
        )
        return {
            "authorization_id": str(authorization_id),
            "status": "skipped",
            "reason": "connection_belongs_to_another_user",
            "owner_user_id": existing_owner,
        }

    client = SnapTradeClient()
    try:
        mapping = map_snaptrade_accounts(
            owner=owner, client=client, authorization_id=str(authorization_id)
        )
    finally:
        client.close()

    trigger = str(payload.get("trigger") or "initial")
    scheduled: list[int] = []
    coalesced = 0
    for entry in mapping["accounts"]:
        broker_account_id = int(entry["broker_account"]["broker_account_id"])
        sync_run_id = create_pending_run(broker_account_id, trigger)
        outcome = enqueue_snaptrade_sync(
            broker_account_id=broker_account_id,
            trigger=trigger,
            reason=str(payload.get("reason") or "connection_added"),
            sync_run_id=sync_run_id,
        )
        if outcome.run_claimed:
            scheduled.append(sync_run_id)
        else:
            discard_pending_run(sync_run_id)
            coalesced += 1

    return {
        "authorization_id": authorization_id,
        "accounts": len(mapping["accounts"]),
        "scheduled_runs": scheduled,
        "coalesced": coalesced,
        "warnings": mapping["warnings"],
    }


async def handle_snaptrade_sync(job: dict[str, Any]) -> dict[str, Any]:
    return await asyncio.to_thread(_run_sync, job)


async def handle_snaptrade_connection_refresh(job: dict[str, Any]) -> dict[str, Any]:
    return await asyncio.to_thread(_run_connection_refresh, job)
