#!/usr/bin/env python3
"""Print portfolio row counts for the E2E identity in real and test DBs.

Read-only diagnostic. The email is read locally from the E2E helper and is never
printed. Only table names and counts are emitted.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REAL = os.environ.get("E2E_REAL_DB_CONTAINER", "supabase_db_StockerPro")
TEST = os.environ.get("E2E_TEST_DB_CONTAINER", "supabase_db_StockerProE2E")


def e2e_email() -> str:
    injected = os.environ.get("E2E_TEST_EMAIL", "").strip()
    if injected:
        return injected
    text = (ROOT / "backend" / "tests" / "e2e" / "helpers.py").read_text(encoding="utf-8")
    match = re.search(r'os\.environ\.get\("E2E_TEST_EMAIL",\s*"([^"]+)"\)', text)
    if not match:
        raise SystemExit("EMAIL_DEFAULT_MISSING")
    return match.group(1)


def counts(container: str, email: str) -> None:
    safe = email.replace("'", "''")
    sql = f"""
WITH u AS (SELECT user_id FROM public.users WHERE email = '{safe}' LIMIT 1)
SELECT 'portfolio_accounts', COUNT(*) FROM public.portfolio_accounts a, u WHERE a.user_id = u.user_id
UNION ALL SELECT 'portfolio_holdings', COUNT(*) FROM public.portfolio_holdings h, u
  WHERE h.account_id IN (SELECT account_id FROM public.portfolio_accounts WHERE user_id = u.user_id)
UNION ALL SELECT 'portfolio_transactions', COUNT(*) FROM public.portfolio_transactions t, u
  WHERE t.account_id IN (SELECT account_id FROM public.portfolio_accounts WHERE user_id = u.user_id)
UNION ALL SELECT 'portfolio_snapshots', COUNT(*) FROM public.portfolio_snapshots s, u
  WHERE s.account_id IN (SELECT account_id FROM public.portfolio_accounts WHERE user_id = u.user_id)
UNION ALL SELECT 'portfolio_brokerages', COUNT(*) FROM public.portfolio_brokerages
ORDER BY 1;
"""
    proc = subprocess.run(
        ["docker", "exec", "-i", container, "psql", "-U", "postgres", "-d", "postgres", "-At", "-c", sql],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        print(f"{container}=ERROR")
        return
    print(f"{container}_COUNTS_BEGIN")
    print(proc.stdout.strip())
    print(f"{container}_COUNTS_END")


def main() -> int:
    email = e2e_email()
    counts(REAL, email)
    counts(TEST, email)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
