"""Flag test/e2e users and stop treating them as production tenants.

1. add ``users.is_test`` (migration 030), default false;
2. mark the existing test/e2e accounts;
3. revoke brokerage connections owned by a non-owner (sandbox residue), so the
   scheduler never enqueues work for them.

Dry run by default. ``--apply`` writes, after backing up the affected rows.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime

import psycopg2

from database import supabase

APPLY = "--apply" in sys.argv
STAMP = datetime.now().strftime("%Y%m%dT%H%M%S")
OUT = os.path.join(tempfile.gettempdir(), "stockerpro_backups", f"test_users_{STAMP}")
LOCAL_DB = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"

# Explicit addresses, not a broad "anything @test.com" rule: production emails
# must never be swept into the test bucket by a domain heuristic.
TEST_EMAILS = [
    "e2e-test@stockerpro-test.com",
    "e2e-test-2026@stockerpro-test.com",
    "e2e-test-auth@stockerpro-test.com",
    "new-user-test2@test.com",
    "e2e-agent-20261127t011439@stockerpro-test.com",
    "stockradartest@gmail.com",
]
OWNER_USER_ID = 1

DDL = [
    "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS is_test boolean NOT NULL DEFAULT false",
    "CREATE INDEX IF NOT EXISTS idx_users_is_test ON public.users (is_test) WHERE is_test",
]


def backup():
    os.makedirs(OUT, exist_ok=True)
    for table in ("users", "portfolio_accounts", "portfolio_brokerage_connections"):
        rows = supabase.table(table).select("*").execute().data or []
        with open(os.path.join(OUT, f"{table}.json"), "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2, default=str)
        print(f"  backup {table}: {len(rows)} rows")


def main() -> int:
    users = supabase.table("users").select("user_id,email").execute().data or []
    test_ids = [u["user_id"] for u in users if u["email"] in TEST_EMAILS]
    other = [u["email"] for u in users if u["email"] not in TEST_EMAILS]
    conns = supabase.table("portfolio_brokerage_connections").select(
        "connection_id,user_id,status,snaptrade_user_id,provider"
    ).execute().data or []
    revoke = [
        c for c in conns
        if int(c["user_id"]) != OWNER_USER_ID
        and c.get("status") == "active"
        and c.get("provider") == "snaptrade"
        and c.get("snaptrade_user_id") == "personal"
    ]

    print(f"APPLY={APPLY}")
    print(f"  users: {len(users)} total; test to flag: {len(test_ids)} -> {test_ids}")
    print(f"  production users kept: {other}")
    print(f"  active non-owner sandbox connections to revoke: "
          f"{[c['connection_id'] for c in revoke]}")

    if not APPLY:
        print("\nDry run. Re-run with --apply.")
        return 0

    backup()
    with psycopg2.connect(LOCAL_DB) as conn:
        with conn.cursor() as cur:
            for stmt in DDL:
                cur.execute(stmt)
            cur.execute(
                "UPDATE public.users SET is_test = true WHERE email = ANY(%s)",
                (TEST_EMAILS,),
            )
            print(f"  flagged {cur.rowcount} users as is_test")
        conn.commit()

    for c in revoke:
        supabase.table("portfolio_brokerage_connections").update(
            {"status": "revoked"}
        ).eq("connection_id", c["connection_id"]).execute()
        print(f"  revoked connection {c['connection_id']} (user {c['user_id']})")

    flagged = supabase.table("users").select("user_id,email,is_test").execute().data or []
    print("\n  result:")
    for u in sorted(flagged, key=lambda x: x["user_id"]):
        print(f"    user {u['user_id']:<5} is_test={u['is_test']!s:<5} {u['email']}")
    print(f"\nbackup: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
