#!/usr/bin/env python3
"""Read-only discovery for the companies.ticker_symbol width change.

Prints schema metadata, index definitions, row counts and maximum stored
lengths only. No credential, token, email or row value is emitted.
"""
from __future__ import annotations

import os
import subprocess

REAL = os.environ.get("E2E_REAL_DB_CONTAINER", "supabase_db_StockerPro")
TEST = os.environ.get("E2E_TEST_DB_CONTAINER", "supabase_db_StockerProE2E")

SQL = r"""
SELECT 'column' AS kind, format_type(a.atttypid, a.atttypmod) AS val
FROM pg_attribute a
WHERE a.attrelid='public.companies'::regclass AND a.attname='ticker_symbol' AND a.attnum>0
UNION ALL
SELECT 'rows', count(*)::text FROM public.companies
UNION ALL
SELECT 'max_length', max(length(ticker_symbol))::text FROM public.companies
UNION ALL
SELECT 'index', indexdef FROM pg_indexes
WHERE schemaname='public' AND tablename='companies'
ORDER BY kind, val;
"""


def query(container: str) -> str:
    proc = subprocess.run(
        ["docker", "exec", "-i", container, "psql", "-U", "postgres", "-d", "postgres",
         "-At", "-F", "|", "-c", SQL],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        detail = proc.stderr.strip() or "psql_failed"
        raise SystemExit(f"DISCOVERY_FAIL={container}: {detail}")
    return proc.stdout.strip()


for label, container in (("REAL", REAL), ("TEST", TEST)):
    print(label)
    print(query(container))
