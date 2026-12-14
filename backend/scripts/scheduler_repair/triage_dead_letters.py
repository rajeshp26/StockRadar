"""Triage the historical dead-letter backlog without destroying audit history.

The 997 ``company_refresh`` dead letters with "Missing company_id or
ticker_symbol" all came from a planner payload bug that is now fixed (the
reconciliation planner emits both fields). They are residue, not live failures.
Rather than delete them, they are marked ``cancelled`` with a ``[triaged]``
prefix so they leave the dead-letter queue but remain inspectable.

Everything else is reported by signature for a human decision. Dry run by
default; ``--apply`` writes and first dumps the affected rows to a JSON file.

Usage: python scripts/scheduler_repair/triage_dead_letters.py [--apply] [--out DIR]
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone

from database import supabase

APPLY = "--apply" in sys.argv
STAMP = datetime.now().strftime("%Y%m%dT%H%M%S")
OUT = (
    sys.argv[sys.argv.index("--out") + 1]
    if "--out" in sys.argv
    else os.path.join(tempfile.gettempdir(), "stockerpro_backups", f"dead_letters_{STAMP}")
)

RESIDUE_MARKERS = (
    # Planner payload bug, fixed: emits company_id and ticker_symbol.
    "Missing company_id or ticker_symbol",
    # NOT NULL columns without a default on the upsert paths.
    "null value in column",
    # migration 005 (field_sources) was not applied at the time; all three
    # columns exist now (verified live).
    "Could not find the 'field_sources' column",
    # Fractional share counts ("0.8" from 0.8B) into a bigint column; CM/TD/RY
    # statements have written successfully since 2026-11-26 with integer counts.
    "invalid input syntax for type integer",
    # price_history price columns were numeric(12,4); widened to (16,4) by
    # scripts/fix_price_history_precision.sql, no recurrence since 2026-08-25.
    "numeric field overflow",
)
TRIAGE_NOTE = "[triaged 2026-12-13: known fixed signature] "
# Never touch anything recent unless the marker is a code-level fix that makes
# the failure impossible to reproduce.
CUTOFF_DAYS = 30
ALWAYS_TRIAGE_MARKERS = (
    # Now returned as a skipped job by job_handler._run_sync.
    "outside the configured Personal owner",
)


def _rows(query):
    out, start = [], 0
    while True:
        batch = (query.range(start, start + 999).execute().data) or []
        out.extend(batch)
        if len(batch) < 1000:
            return out
        start += 1000


def _signature(row: dict) -> str:
    err = str(row.get("last_error") or "")
    return f"{row.get('job_type')}: {err[:80]}"


def main() -> int:
    rows = _rows(
        supabase.table("jobs")
        .select("id,job_type,status,attempts,max_attempts,last_error,created_at,updated_at")
        .eq("status", "dead_letter")
    )
    print(f"dead letters: {len(rows)}")

    cutoff = (datetime.now(timezone.utc) - timedelta(days=CUTOFF_DAYS)).isoformat()

    def _is_residue(row: dict) -> bool:
        err = str(row.get("last_error") or "")
        if any(m in err for m in ALWAYS_TRIAGE_MARKERS):
            return True
        return (row.get("created_at") or "") < cutoff and any(m in err for m in RESIDUE_MARKERS)

    residue = [r for r in rows if _is_residue(r)]
    rest = [r for r in rows if not _is_residue(r)]

    print(f"  older than {CUTOFF_DAYS}d with a known fixed signature : {len(residue)}")
    print(f"  other / recent signatures                          : {len(rest)}")
    for sig, n in Counter(_signature(r) for r in rest).most_common(15):
        print(f"    {n:>4}x {sig}")

    if not APPLY:
        print("\nDry run. Re-run with --apply to mark the residue as cancelled.")
        return 0

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "dead_letters.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2, default=str)
    print(f"\nbackup: {OUT}")

    moved = 0
    for r in residue:
        try:
            supabase.table("jobs").update({
                "status": "cancelled",
                "last_error": TRIAGE_NOTE + str(r.get("last_error") or ""),
                "lease_owner": None,
                "lease_token": None,
                "leased_until": None,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }).eq("id", r["id"]).eq("status", "dead_letter").execute()
            moved += 1
        except Exception as exc:
            print(f"  failed to triage {r['id']}: {exc}")
    print(f"triaged {moved}/{len(residue)} residue rows to cancelled")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
