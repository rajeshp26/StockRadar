"""Stable, upstream-derived keys for SnapTrade activity rows.

The event log's idempotency key must come from what the vendor sent, never from
our mapped output: a mapping tweak must not re-key history and duplicate it.

The identity itself is built in :mod:`services.snaptrade.mapper`
(``activity_identity``) and hashed by the shared, unchanged
``csv_row_fingerprint``; this module only assigns the occurrence suffix that
keeps genuinely identical vendor rows distinct.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from services.snaptrade.mapper import MappedActivity, event_key

if TYPE_CHECKING:
    from collections.abc import Iterable


def assign_occurrences(
    rows: Iterable[MappedActivity], existing: dict[str, int] | None = None
) -> list[tuple[MappedActivity, str]]:
    """Order rows by content, then hand out ``(row, event_key)`` pairs.

    Two rules make a re-sync converge on the same keys:

    1. The occurrence comes from a content fingerprint, never from the upstream
       id (documented as "when available"/nullable) and never from position
       within a page (which shifts when history is re-fetched).
    2. Rows are ordered by content before the index is handed out, so a page
       whose same-day rows arrive in a different order still produces the same
       multiset of keys.
    """
    ordered = sorted(
        rows,
        key=lambda row: (
            row.row_fingerprint,
            row.transaction_date,
            row.activity_type,
            row.activity_sub_type or "",
            row.symbol or "",
            str(row.quantity),
            str(row.unit_price),
            str(row.net_cash_amount),
        ),
    )
    seen: dict[str, int] = dict(existing or {})
    out: list[tuple[MappedActivity, str]] = []
    for row in ordered:
        occurrence = seen.get(row.row_fingerprint, 0)
        seen[row.row_fingerprint] = occurrence + 1
        out.append((row, event_key(row, occurrence)))
    return out


def keys_for(rows: Iterable[MappedActivity]) -> list[str]:
    return [key for _, key in assign_occurrences(rows)]
