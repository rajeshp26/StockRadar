"""Resolve the single configured owner whose data drives shared classification.

This deployment is explicitly single-owner (``SNAPTRADE_MODE=personal``). Shared
derivations — CDR classification, ratio maintenance — must be computed from the
owner's accounts only. Test/e2e users share the same tables, and including their
holdings changed a company's classification: measured, a sandbox account with an
unset ``exchange_override`` on MSFT suppressed the CDR flag for the real user.
"""
from __future__ import annotations

from typing import Any

from config import settings


def personal_owner_user_id() -> int | None:
    try:
        if str(getattr(settings, "SNAPTRADE_MODE", "")).lower() != "personal":
            return None
        owner = getattr(settings, "SNAPTRADE_PERSONAL_OWNER_USER_ID", None)
        return int(owner) if isinstance(owner, int) and owner > 0 else None
    except Exception:
        return None


def owner_account_ids(client: Any) -> list[int]:
    """Active portfolio account ids owned by the configured owner.

    Returns ``[]`` when no owner is configured, so callers can fall back to
    their previous (global) behaviour rather than silently dropping data.
    """
    owner = personal_owner_user_id()
    if owner is None:
        return []
    try:
        rows = (
            client.table("portfolio_accounts")
            .select("account_id")
            .eq("user_id", owner)
            .eq("is_active", True)
            .execute()
        ).data or []
    except Exception:
        return []
    return [int(r["account_id"]) for r in rows if r.get("account_id") is not None]


def test_user_ids(client: Any) -> set[int]:
    """User ids flagged ``is_test``; empty when the column is absent.

    Batch jobs (snapshots, benchmark series) must not compute or store test
    tenants as if they were production. Returning empty before the migration is
    applied keeps the jobs working during a rolling deploy.
    """
    try:
        rows = (
            client.table("users")
            .select("user_id")
            .eq("is_test", True)
            .execute()
        ).data or []
    except Exception:
        return set()
    return {int(r["user_id"]) for r in rows if r.get("user_id") is not None}
