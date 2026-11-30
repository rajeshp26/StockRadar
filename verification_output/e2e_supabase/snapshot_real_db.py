#!/usr/bin/env python3
"""Deterministic read-only fingerprint of the actual app DB fixture tables.

Ordering is explicit because PostgreSQL heap order is not stable enough for a
byte-for-byte before/after assertion. The dump contains only non-secret table
data in memory; the artifact stores hashes, byte counts and table names. It
never writes to the app database and never prints row values.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

CONTAINER = "supabase_db_StockerPro"
TABLES: tuple[tuple[str, str], ...] = (
    ("auth.users", "id"),
    ("public.users", "user_id"),
    ("public.watchlists", "id"),
    ("public.watchlist_items", "watchlist_item_id"),
    ("public.securities", "security_id"),
    ("public.quotes", "security_id"),
    ("public.companies", "company_id"),
    ("public.cdr_ratio_registry", "cdr_ratio"),
)
SEQUENCES = (
    "public.users_user_id_seq",
    "public.watchlists_id_seq",
    "public.watchlist_items_watchlist_item_id_seq",
)


def _psql(sql: str) -> bytes:
    result = subprocess.run(
        ["docker", "exec", CONTAINER, "psql", "-U", "postgres", "-d", "postgres", "-tA", "-c", sql],
        capture_output=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise SystemExit("REAL_DB_SNAPSHOT_FAIL=dump_unavailable")
    return result.stdout


def dump() -> tuple[bytes, dict[str, dict[str, object]]]:
    chunks: list[bytes] = []
    details: dict[str, dict[str, object]] = {}
    for table, primary_key in TABLES:
        sql = f'COPY (SELECT * FROM {table} ORDER BY {primary_key}) TO STDOUT WITH CSV HEADER'
        payload = _psql(sql)
        line_count = len(payload.splitlines())
        row_count = max(line_count - 1, 0)
        chunks.append(table.encode("utf-8") + b"\n" + payload)
        details[table] = {
            "rows": row_count,
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }

    sequence_payload = _psql(
        "SELECT sequencename || '=' || last_value FROM pg_sequences "
        "WHERE schemaname = 'public' AND sequencename IN ("
        + ",".join("'" + name.split(".", 1)[1] + "'" for name in SEQUENCES)
        + ") ORDER BY sequencename"
    )
    chunks.append(b"public.sequences\n" + sequence_payload)
    details["public.sequences"] = {
        "rows": len(sequence_payload.splitlines()),
        "bytes": len(sequence_payload),
        "sha256": hashlib.sha256(sequence_payload).hexdigest(),
    }
    return b"".join(chunks), details


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", required=True)
    ap.add_argument("--compare-to")
    args = ap.parse_args()

    payload, details = dump()
    snapshot = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "container": CONTAINER,
        "method": "ordered-copy-to-stdout",
        "tables": [table for table, _ in TABLES] + ["public.sequences"],
        "details": details,
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")

    if args.compare_to:
        previous = json.loads(Path(args.compare_to).read_text(encoding="utf-8"))
        if previous.get("sha256") != snapshot["sha256"]:
            changed = [
                name for name, info in snapshot["details"].items()
                if name in previous.get("details", {})
                and previous["details"][name].get("sha256") != info.get("sha256")
            ]
            print("REAL_DB_CHANGED=1 tables=" + ",".join(changed))
            return 1
        print("REAL_DB_UNCHANGED=1")
    else:
        print("REAL_DB_SNAPSHOT_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
