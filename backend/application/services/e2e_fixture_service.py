"""Run-scoped E2E fixture provisioning for the API-002 factory route.

This service is the server-side counterpart of verification_output/e2e_fixture_bootstrap.py.
It uses the injected service-role client, never reads committed credentials, and returns
an ID-only manifest: no email, user id, auth id, token or secret is exposed.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
LABEL_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")

DEFAULT_SYMBOLS = ("AAPL", "MSFT", "GOOGL", "META", "NVDA")
DEFAULT_WATCHLIST_NAME = "My Watchlist"
DUAL_LABEL = "dual"
NMS_SECURITY_ID = 2833
NEO_SECURITY_ID = 3128


class E2EFixtureError(Exception):
    """Base class for fixture failures that must not leak internal values."""


class InvalidRunId(E2EFixtureError):
    """The run id is not a safe fixture namespace."""


class FixtureUnavailable(E2EFixtureError):
    """A required catalog, identity or database row is unavailable."""


def validate_run_id(run_id: object) -> str:
    if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
        raise InvalidRunId("invalid_run_id")
    return run_id


def scoped_watchlist_name(run_id: str, label: str) -> str:
    validate_run_id(run_id)
    if not LABEL_RE.fullmatch(label):
        raise InvalidRunId("invalid_fixture_label")
    return f"e2e:{run_id}:{label}"


def is_scoped_name(name: object, run_id: str | None = None) -> bool:
    """True only for names this framework creates; never for user watchlists."""
    if not isinstance(name, str):
        return False
    parts = name.split(":")
    if len(parts) != 3 or parts[0] != "e2e":
        return False
    if not RUN_ID_RE.fullmatch(parts[1]) or not LABEL_RE.fullmatch(parts[2]):
        return False
    return run_id is None or parts[1] == run_id


class E2EFixtureService:
    def __init__(
        self,
        client: Any,
        *,
        email: str | None,
        profile_path: Path | None = None,
    ) -> None:
        self.client = client
        self.email = email
        self.profile_path = profile_path or (
            Path(__file__).resolve().parents[2]
            / "tests" / "system" / "data" / "listing-identity.profile.json"
        )

    # -- small data helpers -------------------------------------------------
    def _select(self, table: str, columns: str = "*", **filters: Any) -> list[dict[str, Any]]:
        query = self.client.table(table).select(columns)
        for column, value in filters.items():
            query = query.eq(column, value)
        return list(query.execute().data or [])

    def _one(self, table: str, **filters: Any) -> dict[str, Any] | None:
        rows = self._select(table, **filters)
        return rows[0] if rows else None

    def _insert(self, table: str, payload: dict[str, Any]) -> dict[str, Any]:
        rows = list(self.client.table(table).insert(payload).execute().data or [])
        if not rows:
            raise FixtureUnavailable("fixture_insert_failed")
        return rows[0]

    def _delete(self, table: str, **filters: Any) -> None:
        query = self.client.table(table).delete()
        for column, value in filters.items():
            query = query.eq(column, value)
        query.execute()

    def _resolve_db_user_id(self) -> int:
        if not self.email:
            raise FixtureUnavailable("fixture_identity_missing")
        users = self.client.auth.admin.list_users()
        matches = [u for u in users if getattr(u, "email", None) == self.email]
        if not matches:
            raise FixtureUnavailable("fixture_identity_missing")
        auth_id = getattr(matches[0], "id", None)
        if not auth_id:
            raise FixtureUnavailable("fixture_identity_missing")
        profile = self._one("users", auth_id=auth_id)
        if not profile or not profile.get("user_id"):
            raise FixtureUnavailable("fixture_profile_missing")
        return int(profile["user_id"])

    # -- catalog seeding ----------------------------------------------------
    def _find_security(self, symbol: str, exchange: str, kind: str) -> dict[str, Any] | None:
        rows = self._select(
            "securities",
            "security_id, company_id, symbol, exchange, kind",
            symbol=symbol,
            exchange=exchange,
            kind=kind,
        )
        return rows[0] if rows else None

    def _ensure_item(self, watchlist_id: int, security: dict[str, Any], position: int) -> bool:
        existing = self._select(
            "watchlist_items",
            "watchlist_item_id",
            watchlist_id=watchlist_id,
            security_id=security["security_id"],
        )
        if existing:
            return False
        self._insert("watchlist_items", {
            "watchlist_id": watchlist_id,
            "company_id": security["company_id"],
            "security_id": security["security_id"],
            "position": position,
            "target_buy": None,
            "target_sell": None,
        })
        return True

    def _ensure_quote(self, security_id: int, current: float, close: float) -> bool:
        if self._one("quotes", security_id=security_id):
            return False
        self._insert("quotes", {
            "security_id": security_id,
            "current_price": current,
            "close_price": close,
            "source": "e2e-fixture",
            "is_stale": False,
        })
        return True

    def _catalog_prices(self) -> dict[int, tuple[float, float]]:
        try:
            data = json.loads(self.profile_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise FixtureUnavailable("fixture_catalog_unavailable") from exc
        prices: dict[int, tuple[float, float]] = {}
        for row in data.get("listings", []):
            sid = row.get("security_id")
            current = row.get("quote_current_price")
            close = row.get("quote_close_price")
            if sid is not None and current is not None and close is not None:
                prices[int(sid)] = (float(current), float(close))
        return prices

    # -- public operations --------------------------------------------------
    def bootstrap(self, run_id: object) -> dict[str, Any]:
        run_id = validate_run_id(run_id)
        db_user_id = self._resolve_db_user_id()

        default_rows = self._select(
            "watchlists",
            "id, watchlist_name",
            user_id=db_user_id,
            is_default=True,
        )
        default_watchlist = default_rows[0] if default_rows else self._insert(
            "watchlists",
            {
                "user_id": db_user_id,
                "watchlist_name": DEFAULT_WATCHLIST_NAME,
                "is_default": True,
            },
        )
        default_id = int(default_watchlist["id"])

        default_items = self._select(
            "watchlist_items", "security_id", watchlist_id=default_id
        )
        position = len(default_items)
        for symbol in DEFAULT_SYMBOLS:
            security = self._find_security(symbol, "NMS", "COMMON")
            if security and self._ensure_item(default_id, security, position):
                position += 1

        dual_name = scoped_watchlist_name(run_id, DUAL_LABEL)
        dual_rows = self._select(
            "watchlists",
            "id, watchlist_name",
            user_id=db_user_id,
            watchlist_name=dual_name,
        )
        dual_watchlist = dual_rows[0] if dual_rows else self._insert(
            "watchlists",
            {
                "user_id": db_user_id,
                "watchlist_name": dual_name,
                "is_default": False,
            },
        )
        dual_id = int(dual_watchlist["id"])

        nms = self._find_security("META", "NMS", "COMMON")
        neo = self._find_security("META", "NEO", "CDR")
        if not nms or not neo:
            raise FixtureUnavailable("listing_catalog_missing")
        if int(nms["security_id"]) != NMS_SECURITY_ID or int(neo["security_id"]) != NEO_SECURITY_ID:
            raise FixtureUnavailable("listing_catalog_changed")

        # The spec creates/removes the NEO row itself; a stale row from an aborted
        # run would make that flow vacuous, so reset it on every bootstrap.
        self._delete("watchlist_items", watchlist_id=dual_id, security_id=NEO_SECURITY_ID)
        self._ensure_item(dual_id, nms, 0)

        catalog_prices = self._catalog_prices()
        for sid in (NMS_SECURITY_ID, NEO_SECURITY_ID):
            if sid in catalog_prices:
                current, close = catalog_prices[sid]
                self._ensure_quote(sid, current, close)

        default_count = len(self._select(
            "watchlist_items", "watchlist_item_id", watchlist_id=default_id
        ))
        dual_count = len(self._select(
            "watchlist_items", "watchlist_item_id", watchlist_id=dual_id
        ))
        if default_count < 1 or dual_count < 1:
            raise FixtureUnavailable("fixture_not_ready")

        return {
            "version": 1,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "run_id": run_id,
            "watchlists": {
                "default": {
                    "id": default_id,
                    "name": default_watchlist["watchlist_name"],
                    "item_count": default_count,
                },
                "dual_listing": {
                    "id": dual_id,
                    "name": dual_watchlist["watchlist_name"],
                    "item_count": dual_count,
                    "nms_security_id": NMS_SECURITY_ID,
                    "neo_security_id": NEO_SECURITY_ID,
                },
            },
        }

    def delete_run(self, run_id: object) -> bool:
        """Delete only this run's scoped watchlists. Never touch a user list."""
        run_id = validate_run_id(run_id)
        rows = self._select(
            "watchlists", "id, watchlist_name",
            watchlist_name=scoped_watchlist_name(run_id, DUAL_LABEL),
        )
        deletable: list[tuple[int, dict[str, Any]]] = []
        for row in rows:
            if not is_scoped_name(row.get("watchlist_name"), run_id):
                continue
            try:
                watchlist_id = int(row["id"])
            except (KeyError, TypeError, ValueError):
                continue
            deletable.append((watchlist_id, row))
        if not deletable:
            return False
        for watchlist_id, _row in deletable:
            self._delete("watchlist_items", watchlist_id=watchlist_id)
            self._delete("watchlists", id=watchlist_id)
        return True
