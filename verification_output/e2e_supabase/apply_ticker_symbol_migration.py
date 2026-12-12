#!/usr/bin/env python3
"""Rehearse, then apply migration 023 to an explicitly named Supabase container.

The default target is the isolated test Supabase. Passing --container targets a
different database and must only be used by an authorized operator. The helper
prints only schema metadata, counts and length checks - never row values or
credentials.
"""
from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = (
    ROOT / "backend" / "supabase" / "migrations" / "023_widen_companies_ticker_symbol.sql"
)
PARSER = argparse.ArgumentParser(description=__doc__)
PARSER.add_argument(
    "--container",
    default=os.environ.get("E2E_TEST_DB_CONTAINER", "supabase_db_StockerProE2E"),
    help="target Supabase Docker container (default: isolated test database)",
)
CONTAINER = PARSER.parse_args().container
REHEARSAL_SYMBOL = "ABCDEFGHIJKLMNOPQR"  # synthetic 18-char value, not a real ticker

WIDTH_SQL = """
SELECT format_type(a.atttypid, a.atttypmod)
FROM pg_attribute a
WHERE a.attrelid='public.companies'::regclass
  AND a.attname='ticker_symbol' AND a.attnum>0;
"""

VERIFY_SQL = f"""
DO $verify$
DECLARE current_width text;
        stored_length int;
BEGIN
    SELECT format_type(a.atttypid, a.atttypmod) INTO current_width
    FROM pg_attribute a
    WHERE a.attrelid='public.companies'::regclass
      AND a.attname='ticker_symbol' AND a.attnum>0;
    IF current_width IS DISTINCT FROM 'character varying(20)' THEN
        RAISE EXCEPTION 'WIDTH_AFTER_MIGRATION_UNEXPECTED=%', current_width;
    END IF;

    INSERT INTO public.companies (ticker_symbol, company_name)
    VALUES ('{REHEARSAL_SYMBOL}', 'width rehearsal');
    SELECT max(length(ticker_symbol)) INTO stored_length
    FROM public.companies WHERE ticker_symbol='{REHEARSAL_SYMBOL}';
    IF stored_length IS DISTINCT FROM 18 THEN
        RAISE EXCEPTION 'WIDTH_REHEARSAL_INSERT_UNEXPECTED=%', stored_length;
    END IF;
    RAISE NOTICE 'REHEARSAL_OK width=% inserted_length=%', current_width, stored_length;
END
$verify$;
"""


def psql(sql: str, *, stdin: bool = False, tuples_only: bool = False) -> subprocess.CompletedProcess[bytes]:
    cmd = ["docker", "exec", "-i", CONTAINER, "psql", "-v", "ON_ERROR_STOP=1",
           "-U", "postgres", "-d", "postgres"]
    if tuples_only:
        cmd.append("-At")
    if not stdin:
        cmd += ["-c", sql]
    return subprocess.run(cmd, input=sql.encode() if stdin else None, capture_output=True)


def scalar(sql: str) -> str:
    proc = psql(sql, tuples_only=True)
    if proc.returncode != 0:
        raise SystemExit(f"WIDTH_QUERY_FAIL: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout.decode(errors="replace").strip()


GRANTS_SQL = """
SELECT grantee || ':' || privilege_type
FROM information_schema.role_table_grants
WHERE table_schema='public' AND table_name='super_investor_current_holdings'
ORDER BY 1;
"""


if not MIGRATION.is_file():
    raise SystemExit(f"MIGRATION_MISSING={MIGRATION.name}")
migration_sql = MIGRATION.read_text(encoding="utf-8")

print(f"TARGET_CONTAINER={CONTAINER}")
print(f"WIDTH_BEFORE={scalar(WIDTH_SQL)}")
rows_before = scalar("SELECT count(*) FROM public.companies;")
grants_before = psql(GRANTS_SQL, tuples_only=True)
if grants_before.returncode != 0:
    raise SystemExit("GRANTS_QUERY_FAIL=before")

# Rehearsal: apply, verify a >10 char write succeeds, then roll everything back.
rehearsal = "BEGIN;\n" + migration_sql + "\n" + VERIFY_SQL + "\nROLLBACK;\n"
rehearsal_proc = psql(rehearsal, stdin=True)
if rehearsal_proc.returncode != 0:
    raise SystemExit(
        "MIGRATION_REHEARSAL_FAIL: "
        + rehearsal_proc.stderr.decode(errors="replace").strip()
    )
print("MIGRATION_REHEARSAL=pass")

# Idempotent permanent application.
apply_proc = psql(migration_sql, stdin=True)
if apply_proc.returncode != 0:
    raise SystemExit(
        "MIGRATION_APPLY_FAIL: " + apply_proc.stderr.decode(errors="replace").strip()
    )
print("MIGRATION_APPLY=pass")

width_after = scalar(WIDTH_SQL)
rows_after = scalar("SELECT count(*) FROM public.companies;")
rehearsal_rows = scalar(
    f"SELECT count(*) FROM public.companies WHERE ticker_symbol='{REHEARSAL_SYMBOL}';"
)
grants_after = psql(GRANTS_SQL, tuples_only=True)
if grants_after.returncode != 0:
    raise SystemExit("GRANTS_QUERY_FAIL=after")
print(f"WIDTH_AFTER={width_after}")
print(f"ROWS_BEFORE={rows_before}")
print(f"ROWS_AFTER={rows_after}")
print(f"REHEARSAL_ROWS_REMAINING={rehearsal_rows}")
print(f"VIEW_GRANTS_PRESERVED={grants_before.stdout == grants_after.stdout}")

if width_after != "character varying(20)":
    raise SystemExit("WIDTH_VERIFICATION_FAIL")
if rows_before != rows_after:
    raise SystemExit("ROW_COUNT_CHANGED")
if rehearsal_rows != "0":
    raise SystemExit("REHEARSAL_DATA_LEAK")
if grants_before.stdout != grants_after.stdout:
    raise SystemExit("VIEW_GRANTS_CHANGED")
print("MIGRATION_VERIFIED=true")
