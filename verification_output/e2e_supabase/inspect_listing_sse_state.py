#!/usr/bin/env python3
"""Inspect the isolated test DB rows that drive listing-scoped SSE frames.

Read-only diagnostic. Prints only listing identifiers and prices; no credentials,
emails, tokens, or key values are emitted.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTAINER = os.environ.get("E2E_TEST_DB_CONTAINER", "supabase_db_StockerProE2E")

SQL = """
SELECT 'security', s.security_id::text, s.symbol, s.provider_symbol, s.exchange, s.kind, s.currency
FROM public.securities s WHERE s.symbol = 'META'
UNION ALL
SELECT 'quote', q.security_id::text, '', '', '', '', coalesce(q.current_price::text, 'null') || '/' || coalesce(q.close_price::text, 'null')
FROM public.quotes q WHERE q.security_id IN (SELECT security_id FROM public.securities WHERE symbol = 'META')
ORDER BY 1, 2;
"""

proc = subprocess.run(
    ["docker", "exec", "-i", CONTAINER, "psql", "-U", "postgres", "-d", "postgres", "-At", "-F", "|", "-c", SQL],
    cwd=ROOT,
    capture_output=True,
    text=True,
)
if proc.returncode != 0:
    raise SystemExit("LISTING_STATE_QUERY_FAIL=" + (proc.stderr.strip().splitlines() or ["psql_failed"])[-1])
print(proc.stdout.strip())
