#!/usr/bin/env python3
"""Reset the isolated E2E database to the deterministic seed baseline.

This script is deliberately pinned to the E2E container name. It never touches
the actual app Supabase container. No secret values are printed.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKDIR = ROOT / "verification_output" / "e2e_supabase"
CONTAINER = "supabase_db_StockerProE2E"
SEED = WORKDIR / "supabase" / "seed.sql"


def _psql(sql: str | None = None, stdin: bytes | None = None) -> int:
    command = ["docker", "exec", "-i", CONTAINER, "psql", "-U", "postgres", "-d", "postgres",
               "-q", "-v", "ON_ERROR_STOP=1"]
    command += ["-f", "-"] if stdin is not None else ["-c", sql or ""]
    result = subprocess.run(command, input=stdin, capture_output=True, timeout=180)
    if result.returncode != 0:
        err = result.stderr.decode("utf-8", errors="replace").splitlines()
        print("TEST_DB_RESET_FAIL=" + (err[-1] if err else "psql_failed"))
    return result.returncode


def main() -> int:
    statements = (
        "DROP SCHEMA IF EXISTS public CASCADE;"
        "CREATE SCHEMA public;"
        "GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;"
        "DELETE FROM auth.users;"
    )
    if _psql(sql=statements) != 0:
        return 1
    if _psql(stdin=SEED.read_bytes()) != 0:
        return 1
    grants = (
        "GRANT ALL ON ALL TABLES IN SCHEMA public TO postgres, anon, authenticated, service_role;"
        "GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO postgres, anon, authenticated, service_role;"
        "GRANT ALL ON ALL FUNCTIONS IN SCHEMA public TO postgres, anon, authenticated, service_role;"
    )
    if _psql(sql=grants) != 0:
        return 1
    print("TEST_DB_RESET_OK=seeded_baseline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
