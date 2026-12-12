"""Durable enqueue for SnapTrade sync jobs (design §13, PR-1).

The generic ``SchedulerRepository.enqueue_job`` must not be reused here: its
"already running" branch writes a follow-up into ``company_refresh_requests``
keyed by ``resource_id``, which for a sync job is a broker-account id and can
collide with a real company id. The failure is silent (the insert exception is
swallowed), so a later consumer can refresh the wrong company.

This helper has the four properties the design requires:

1. a ``pending`` job absorbs the new trigger/reason and keeps the run id it
   already points at (the caller discards its own run);
2. a ``running`` job returns ``coalesced`` and writes **no** follow-up row;
3. a unique-index violation on insert is ``coalesced``, never a 5xx — two
   webhook deliveries racing must not fail the request;
4. the outcome states whether the caller's freshly created ``pending`` run was
   claimed, so the caller never discards a run the job will execute.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from database import supabase

logger = logging.getLogger(__name__)

JOB_TYPE = "snaptrade_sync"
CONNECTION_JOB_TYPE = "snaptrade_connection_refresh"
JOBS_TABLE = "jobs"

ENQUEUED = "enqueued"
COALESCED = "coalesced"


@dataclass(frozen=True)
class EnqueueOutcome:
    status: str
    #: True when the caller's ``sync_run_id`` is the run this job will execute.
    run_claimed: bool
    job_id: Any = None


def dedupe_key(broker_account_id: int) -> str:
    """One sync in flight per broker account (partial unique index on jobs)."""
    return f"snaptrade_sync:{broker_account_id}"


def _active_job(key: str) -> dict[str, Any] | None:
    res = (
        supabase.table(JOBS_TABLE)
        .select("id, status, payload")
        .eq("dedupe_key", key)
        .in_("status", ["pending", "running"])
        .limit(1)
        .execute()
    )
    return res.data[0] if res.data else None


def create_pending_run(broker_account_id: int, trigger: str) -> int:
    """Persist the run row before the job exists so the API can return its id."""
    if trigger not in {"initial", "webhook", "scheduled", "manual"}:
        trigger = "manual"
    created = (
        supabase.table("portfolio_sync_runs")
        .insert(
            {
                "broker_account_id": broker_account_id,
                "trigger": trigger,
                "status": "pending",
                "started_at": datetime.now(UTC).isoformat(),
            }
        )
        .execute()
    )
    return int(created.data[0]["sync_run_id"])


def enqueue_snaptrade_sync(
    *,
    broker_account_id: int,
    trigger: str,
    reason: str = "routine",
    sync_run_id: int | None = None,
    not_before: str | None = None,
    priority: int = 50,
) -> EnqueueOutcome:
    key = dedupe_key(broker_account_id)
    existing = _active_job(key)

    if existing:
        if existing["status"] == "pending":
            # Merge ONLY the newest trigger/reason into the job that is already
            # queued (design §13). Overwriting ``sync_run_id`` would claim the
            # caller's run and leave the run the job actually points at pending
            # forever, so the caller must discard its own run instead.
            payload = {
                **(existing.get("payload") or {}),
                "broker_account_id": broker_account_id,
                "trigger": trigger,
                "reason": reason,
            }
            updated = (
                supabase.table(JOBS_TABLE)
                .update({"payload": payload, "priority": max(priority, 50)})
                .eq("id", existing["id"])
                .eq("status", "pending")
                .execute()
            )
            if not (updated.data or []):
                # The worker claimed the job between our read and this update:
                # it will execute the run it already holds, so this caller's run
                # is not claimed either.
                return EnqueueOutcome(COALESCED, run_claimed=False, job_id=existing["id"])
            return EnqueueOutcome(COALESCED, run_claimed=False, job_id=existing["id"])

        logger.info(
            "SnapTrade sync for broker account %s is already running; coalesced",
            broker_account_id,
        )
        return EnqueueOutcome(COALESCED, run_claimed=False, job_id=existing["id"])

    row: dict[str, Any] = {
        "job_type": JOB_TYPE,
        "dedupe_key": key,
        "payload": {
            "broker_account_id": broker_account_id,
            "trigger": trigger,
            "reason": reason,
            **({"sync_run_id": sync_run_id} if sync_run_id is not None else {}),
        },
        "resource_type": "broker_account",
        "resource_id": str(broker_account_id),
        "priority": priority,
        "status": "pending",
    }
    if not_before:
        row["not_before"] = not_before
        row["available_at"] = not_before

    try:
        created = supabase.table(JOBS_TABLE).insert(row).execute()
    except Exception as exc:  # unique index race is coalescing, not failure
        if "duplicate key" in str(exc).lower():
            logger.info(
                "Concurrent enqueue for broker account %s coalesced by the unique index",
                broker_account_id,
            )
            return EnqueueOutcome(COALESCED, run_claimed=False)
        raise
    job_id = (created.data or [{}])[0].get("id")
    return EnqueueOutcome(ENQUEUED, run_claimed=True, job_id=job_id)


def discard_pending_run(sync_run_id: int | None) -> None:
    """Remove a ``pending`` run that no job will ever claim.

    Only a run that never started is removed: it holds no data, and leaving it
    behind would make ``GET /sync/{id}`` poll a row no worker will execute.
    """
    if sync_run_id is None:
        return
    supabase.table("portfolio_sync_runs").delete().eq(
        "sync_run_id", sync_run_id
    ).eq("status", "pending").execute()


def cancel_pending_jobs(broker_account_id: int) -> int:
    """Drop queued sync jobs for an account that is no longer mapped."""
    res = (
        supabase.table(JOBS_TABLE)
        .select("id")
        .eq("dedupe_key", dedupe_key(broker_account_id))
        .eq("status", "pending")
        .execute()
    )
    ids = [row["id"] for row in res.data or []]
    if not ids:
        return 0
    supabase.table(JOBS_TABLE).update({"status": "cancelled"}).in_("id", ids).execute()
    return len(ids)


def connection_dedupe_key(authorization_id: str) -> str:
    return f"snaptrade_connection:{authorization_id}"


def enqueue_connection_refresh(
    *,
    authorization_id: str,
    trigger: str = "webhook",
    reason: str = "connection_added",
) -> EnqueueOutcome:
    """Map a newly added connection and fan out per-account initial syncs.

    ``CONNECTION_ADDED`` can arrive when the callback never fired (browser
    closed, redirect blocked). Mapping needs two vendor reads, so it runs in the
    worker — the webhook endpoint must answer ``200`` before doing sync work.
    """
    key = connection_dedupe_key(authorization_id)
    existing = _active_job(key)
    if existing:
        return EnqueueOutcome(COALESCED, run_claimed=False, job_id=existing["id"])

    row: dict[str, Any] = {
        "job_type": CONNECTION_JOB_TYPE,
        "dedupe_key": key,
        "payload": {
            "authorization_id": authorization_id,
            "trigger": trigger,
            "reason": reason,
        },
        "resource_type": "brokerage_authorization",
        "resource_id": authorization_id,
        "priority": 60,
        "status": "pending",
    }
    try:
        created = supabase.table(JOBS_TABLE).insert(row).execute()
    except Exception as exc:  # unique index race is coalescing, not failure
        if "duplicate key" in str(exc).lower():
            return EnqueueOutcome(COALESCED, run_claimed=False)
        raise
    return EnqueueOutcome(
        ENQUEUED, run_claimed=True, job_id=(created.data or [{}])[0].get("id")
    )
