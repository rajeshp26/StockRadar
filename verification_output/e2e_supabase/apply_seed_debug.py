#!/usr/bin/env python3
"""Apply the E2E seed directly with psql to surface SQL errors, without secrets."""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEED = ROOT / "verification_output" / "e2e_supabase" / "supabase" / "seed.sql"


def main() -> int:
    result = subprocess.run(
        [
            "docker", "exec", "-i", "supabase_db_StockerProE2E",
            "psql", "-U", "postgres", "-d", "postgres", "-q", "-v", "ON_ERROR_STOP=1", "-f", "-",
        ],
        input=SEED.read_bytes(),
        capture_output=True,
        timeout=180,
    )
    if result.stdout:
        print("STDOUT_LAST=" + result.stdout.decode("utf-8", errors="replace").splitlines()[-1])
    if result.stderr:
        lines = result.stderr.decode("utf-8", errors="replace").splitlines()
        for line in lines[:12]:
            print("STDERR=" + line)
    print("APPLY_RC=" + str(result.returncode))
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
