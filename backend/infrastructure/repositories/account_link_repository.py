# backend/infrastructure/repositories/account_link_repository.py
"""Persistence for the logical pairing of a CSV account and a live account.

The two ingest paths keep separate ``portfolio_accounts`` rows and event
streams (merging them double-counts the same trade). This repository stores the
decision that the two rows describe one real-world account, and which side the
read model should present.

No business logic beyond the invariants of the link itself: a pair is unique,
one side may be confirmed only once, and a rejected suggestion is never
silently resurrected.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from database import supabase
from shared.time_utils import now_iso

if TYPE_CHECKING:
    from supabase import Client

logger = logging.getLogger(__name__)

VALID_STATUSES = frozenset({"suggested", "confirmed", "rejected"})
VALID_SIDES = frozenset({"csv", "live"})


class AccountLinkError(ValueError):
    """A link operation the caller asked for is not legal."""


class AccountLinkRepository:
    def __init__(self, client: Client = supabase):
        self.client = client

    # ------------------------------------------------------------------ reads

    def get(self, link_id: int) -> dict[str, Any] | None:
        try:
            res = (
                self.client.table("portfolio_account_links")
                .select("*")
                .eq("link_id", link_id)
                .limit(1)
                .execute()
            )
            return (res.data or [None])[0]
        except Exception as e:
            logger.error("Failed to read account link %s: %s", link_id, e)
            return None

    def list_for_user(
        self, user_id: int, status: str | None = None
    ) -> list[dict[str, Any]]:
        """Links with both account rows embedded as ``csv_account``/``live_account``."""
        try:
            query = (
                self.client.table("portfolio_account_links")
                .select("*")
                .eq("user_id", user_id)
                .order("created_at", desc=True)
            )
            if status is not None:
                query = query.eq("status", status)
            links = (query.execute()).data or []
            if not links:
                return []
            account_ids = sorted(
                {
                    int(row["csv_account_id"])
                    for row in links
                }
                | {
                    int(row["live_account_id"])
                    for row in links
                }
            )
            accounts = (
                self.client.table("portfolio_accounts")
                .select(
                    "account_id, account_name, account_type, currency, "
                    "is_active, data_source, account_external_id"
                )
                .in_("account_id", account_ids)
                .execute()
            ).data or []
            by_id = {int(a["account_id"]): a for a in accounts}
            for link in links:
                link["csv_account"] = by_id.get(int(link["csv_account_id"]))
                link["live_account"] = by_id.get(int(link["live_account_id"]))
            return links
        except Exception as e:
            logger.error("Failed to list account links for user %s: %s", user_id, e)
            return []

    def hidden_account_ids(self, user_id: int) -> set[int]:
        """Accounts the read model must not present.

        A confirmed link exposes exactly one side: the non-``primary_side``
        account is hidden. Suggested and rejected links hide nothing.
        """
        try:
            rows = (
                self.client.table("portfolio_account_links")
                .select("csv_account_id, live_account_id, primary_side")
                .eq("user_id", user_id)
                .eq("status", "confirmed")
                .execute()
            ).data or []
        except Exception as e:
            # A read failure must not hide accounts (that would silently empty a
            # dashboard); it also must not double-count forever. Fail open and
            # log loudly so the gate/telemetry sees it.
            logger.error(
                "Failed to read confirmed account links for user %s: %s", user_id, e
            )
            return set()
        hidden: set[int] = set()
        for row in rows:
            if row.get("primary_side") == "live":
                hidden.add(int(row["csv_account_id"]))
            else:
                hidden.add(int(row["live_account_id"]))
        return hidden

    def confirmed_for_accounts(
        self, user_id: int, account_ids: list[int]
    ) -> list[dict[str, Any]]:
        """Confirmed links that touch any of ``account_ids``.

        Small table, filtered in Python: the PostgREST ``or_`` spelling for two
        different columns is fragile, and the correctness rule (one side per
        account) is enforced by the partial unique indexes.
        """
        if not account_ids:
            return []
        wanted = {int(a) for a in account_ids}
        try:
            rows = (
                self.client.table("portfolio_account_links")
                .select("*")
                .eq("user_id", user_id)
                .eq("status", "confirmed")
                .execute()
            ).data or []
        except Exception as e:
            logger.error(
                "Failed to read confirmed links for accounts %s: %s", account_ids, e
            )
            return []
        return [
            row
            for row in rows
            if int(row["csv_account_id"]) in wanted
            or int(row["live_account_id"]) in wanted
        ]

    def primary_for_account(self, user_id: int, account_id: int) -> int:
        """Map a linked account to the side the read model presents.

        A deep link or a stale selection can still name the hidden side. The
        read model must resolve it to the primary instead of returning an empty
        chart. Unknown accounts are returned unchanged.
        """
        try:
            rows = (
                self.client.table("portfolio_account_links")
                .select("csv_account_id, live_account_id, primary_side")
                .eq("user_id", user_id)
                .eq("status", "confirmed")
                .execute()
            ).data or []
        except Exception as e:
            logger.error(
                "Failed to resolve primary side for account %s: %s", account_id, e
            )
            return account_id
        for row in rows:
            csv_id = int(row["csv_account_id"])
            live_id = int(row["live_account_id"])
            if account_id not in (csv_id, live_id):
                continue
            return live_id if row.get("primary_side") == "live" else csv_id
        return account_id

    # ----------------------------------------------------------------- writes

    def _confirmed_sides(self, user_id: int) -> set[int]:
        rows = (
            self.client.table("portfolio_account_links")
            .select("csv_account_id, live_account_id")
            .eq("user_id", user_id)
            .eq("status", "confirmed")
            .execute()
        ).data or []
        sides: set[int] = set()
        for row in rows:
            sides.add(int(row["csv_account_id"]))
            sides.add(int(row["live_account_id"]))
        return sides

    def upsert_suggested(
        self,
        *,
        user_id: int,
        csv_account_id: int,
        live_account_id: int,
        match_method: str,
        match_score: float,
        evidence: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Record a matcher proposal without ever overwriting a user decision."""
        if csv_account_id == live_account_id:
            return None
        try:
            existing = (
                self.client.table("portfolio_account_links")
                .select("*")
                .eq("csv_account_id", csv_account_id)
                .eq("live_account_id", live_account_id)
                .limit(1)
                .execute()
            ).data or []
            if existing:
                row = existing[0]
                if row["status"] != "suggested":
                    # confirmed or rejected: the user decision is authoritative.
                    return row
                updated = (
                    self.client.table("portfolio_account_links")
                    .update(
                        {
                            "match_method": match_method,
                            "match_score": round(float(match_score), 6),
                            "evidence": evidence,
                            "updated_at": now_iso(),
                        }
                    )
                    .eq("link_id", row["link_id"])
                    .execute()
                ).data or []
                return updated[0] if updated else row

            confirmed_sides = self._confirmed_sides(user_id)
            if csv_account_id in confirmed_sides or live_account_id in confirmed_sides:
                # One side is already part of a confirmed logical account.
                return None

            created = (
                self.client.table("portfolio_account_links")
                .insert(
                    {
                        "user_id": user_id,
                        "csv_account_id": csv_account_id,
                        "live_account_id": live_account_id,
                        "status": "suggested",
                        "primary_side": "live",
                        "match_method": match_method,
                        "match_score": round(float(match_score), 6),
                        "evidence": evidence,
                    }
                )
                .execute()
            ).data or []
            return created[0] if created else None
        except Exception as e:
            logger.error(
                "Failed to upsert suggested link %s<->%s: %s",
                csv_account_id,
                live_account_id,
                e,
            )
            return None

    def confirm(self, link_id: int, primary_side: str) -> dict[str, Any]:
        if primary_side not in VALID_SIDES:
            raise AccountLinkError(f"invalid primary_side: {primary_side!r}")
        link = self.get(link_id)
        if link is None:
            raise AccountLinkError(f"account link {link_id} not found")
        if link["status"] == "rejected":
            raise AccountLinkError("a rejected link cannot be confirmed")
        self._assert_side_free(
            user_id=int(link["user_id"]),
            csv_account_id=int(link["csv_account_id"]),
            live_account_id=int(link["live_account_id"]),
            except_link_id=link_id,
        )
        updated = (
            self.client.table("portfolio_account_links")
            .update(
                {
                    "status": "confirmed",
                    "primary_side": primary_side,
                    "decided_at": now_iso(),
                    "updated_at": now_iso(),
                }
            )
            .eq("link_id", link_id)
            .execute()
        ).data or []
        if not updated:
            raise AccountLinkError(f"failed to confirm account link {link_id}")
        return updated[0]

    def reject(self, link_id: int) -> dict[str, Any]:
        link = self.get(link_id)
        if link is None:
            raise AccountLinkError(f"account link {link_id} not found")
        updated = (
            self.client.table("portfolio_account_links")
            .update(
                {
                    "status": "rejected",
                    "decided_at": now_iso(),
                    "updated_at": now_iso(),
                }
            )
            .eq("link_id", link_id)
            .execute()
        ).data or []
        if not updated:
            raise AccountLinkError(f"failed to reject account link {link_id}")
        return updated[0]

    def set_primary(self, link_id: int, primary_side: str) -> dict[str, Any]:
        if primary_side not in VALID_SIDES:
            raise AccountLinkError(f"invalid primary_side: {primary_side!r}")
        link = self.get(link_id)
        if link is None:
            raise AccountLinkError(f"account link {link_id} not found")
        if link["status"] != "confirmed":
            raise AccountLinkError("only a confirmed link has a primary side")
        updated = (
            self.client.table("portfolio_account_links")
            .update({"primary_side": primary_side, "updated_at": now_iso()})
            .eq("link_id", link_id)
            .execute()
        ).data or []
        if not updated:
            raise AccountLinkError(f"failed to set primary side for link {link_id}")
        return updated[0]

    def _assert_side_free(
        self,
        *,
        user_id: int,
        csv_account_id: int,
        live_account_id: int,
        except_link_id: int,
    ) -> None:
        rows = (
            self.client.table("portfolio_account_links")
            .select("link_id, csv_account_id, live_account_id")
            .eq("user_id", user_id)
            .eq("status", "confirmed")
            .execute()
        ).data or []
        for row in rows:
            if int(row["link_id"]) == int(except_link_id):
                continue
            if csv_account_id in (int(row["csv_account_id"]), int(row["live_account_id"])) or (
                live_account_id in (int(row["csv_account_id"]), int(row["live_account_id"]))
            ):
                raise AccountLinkError(
                    "one side is already confirmed in another logical account"
                )
