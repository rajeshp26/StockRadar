"""Read-only pre-flight for the SnapTrade migration (024).

Design §17 step 2 adds ``uq_portfolio_accounts_identity``. That constraint fails
if duplicate accounts already exist, and the migration must never delete
accounts to make itself succeed - a human decides the merge. This script prints
the duplicate groups and the existence of every table / constraint migration 024
is responsible for, then exits:

    0  safe to apply (no duplicates)
    2  duplicates exist - human decision required, migration not applied
    1  database unreachable

Usage:
    python scripts/check_snaptrade_migration_prereqs.py
"""
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
LOCAL_DB = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"

TABLES = (
    "portfolio_brokerage_connections",
    "portfolio_broker_accounts",
    "portfolio_sync_runs",
    "portfolio_broker_positions",
    "portfolio_broker_cash",
    "portfolio_webhook_deliveries",
)


def main() -> int:
    sys.path.insert(0, str(BACKEND))
    import psycopg2

    try:
        conn = psycopg2.connect(LOCAL_DB, connect_timeout=5)
    except Exception as exc:  # unreachable is reported, never read as "clean"
        print(f"DB UNREACHABLE: {exc}")
        return 1

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT user_id, brokerage_id, account_external_id, count(*)
            FROM portfolio_accounts
            WHERE account_external_id IS NOT NULL
            GROUP BY 1, 2, 3
            HAVING count(*) > 1
            ORDER BY 4 DESC
            """
        )
        duplicates = cur.fetchall()

        cur.execute(
            "SELECT to_regclass('public.portfolio_accounts'), "
            "to_regclass('public.portfolio_brokerages'), "
            "to_regclass('public.users')"
        )
        base = cur.fetchone()

        found = {}
        for table in TABLES:
            cur.execute(
                "SELECT to_regclass(%s), "
                "(SELECT count(*) FROM information_schema.columns "
                " WHERE table_schema='public' AND table_name=%s)",
                (f"public.{table}", table),
            )
            found[table] = cur.fetchone()

        cur.execute(
            "SELECT count(*) FROM pg_constraint "
            "WHERE conname='uq_portfolio_accounts_identity'"
        )
        has_constraint = cur.fetchone()[0]

        cur.execute(
            "SELECT brokerage_id, brokerage_name, country_code, is_active "
            "FROM portfolio_brokerages WHERE brokerage_code='snaptrade'"
        )
        brokerage = cur.fetchall()

    conn.close()

    print(f"base tables        : {base}")
    print(f"unique constraint  : {'present' if has_constraint else 'absent'}")
    print(f"snaptrade brokerage: {brokerage or 'absent'}")
    for table, (exists, columns) in found.items():
        state = "present" if exists else "absent"
        print(f"  {table:<34} {state:<8} columns={columns}")

    if duplicates:
        print(f"\nDUPLICATES: {len(duplicates)} group(s) block the unique constraint")
        for user_id, brokerage_id, external_id, count in duplicates:
            print(f"  user={user_id} brokerage={brokerage_id} external={external_id} x{count}")
        print("Human decision required: merge or retire the duplicate accounts first.")
        return 2

    print("\nNo duplicate portfolio_accounts rows; design §17 step 2 is safe to apply.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
