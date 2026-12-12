#!/usr/bin/env python3
"""Read-only comparison of public column widths in the real and isolated DBs.

Prints only schema metadata (table, column, type), never row values or secrets.
"""
from __future__ import annotations

import os
import subprocess

REAL = os.environ.get("E2E_REAL_DB_CONTAINER", "supabase_db_StockerPro")
TEST = os.environ.get("E2E_TEST_DB_CONTAINER", "supabase_db_StockerProE2E")

SQL = """
SELECT table_name, column_name, data_type, character_maximum_length
FROM information_schema.columns
WHERE table_schema='public'
  AND ((table_name='securities' AND column_name IN ('symbol','exchange','kind','provider_symbol','currency'))
    OR (table_name='companies' AND column_name IN ('ticker_symbol','exchange','sector')))
ORDER BY table_name, column_name;
"""


def query(container: str) -> str:
    proc = subprocess.run(
        ["docker", "exec", "-i", container, "psql", "-U", "postgres", "-d", "postgres",
         "-At", "-F", "|", "-c", SQL],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(f"SCHEMA_QUERY_FAIL={container}")
    return proc.stdout.strip()


print("REAL")
print(query(REAL))
print("TEST")
print(query(TEST))
