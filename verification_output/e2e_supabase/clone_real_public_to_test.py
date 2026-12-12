#!/usr/bin/env python3
"""Clone real Supabase public data into the isolated E2E Supabase DB.

This is test-only setup for the isolated-test-DB model:
- the real Supabase is read once here to capture the baseline public data
- the running app/backend reads and writes only the isolated test DB
Cloning makes the test DB's public data consistent so write-side FKs/catalog
lookups don't fail because the isolated DB is empty/stale.

No credentials or row values are printed. Only container names, counts, and
exit status are emitted.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REAL_DB_CONTAINER = os.environ.get("E2E_REAL_DB_CONTAINER", "supabase_db_StockerPro")
TEST_DB_CONTAINER = os.environ.get("E2E_TEST_DB_CONTAINER", "supabase_db_StockerProE2E")
DB_NAME = os.environ.get("E2E_DB_NAME", "postgres")
DB_USER = os.environ.get("E2E_DB_USER", "postgres")


def _run(cmd: list[str], *, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(cmd, cwd=ROOT, input=stdin, capture_output=True)


def _psql(container: str, sql: str) -> subprocess.CompletedProcess[bytes]:
    return _run(
        [
            "docker",
            "exec",
            "-i",
            container,
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            DB_USER,
            "-d",
            DB_NAME,
            "-At",
            "-c",
            sql,
        ]
    )


def _public_tables(container: str) -> list[str]:
    sql = (
        "SELECT quote_ident(schemaname) || '.' || quote_ident(tablename) "
        "FROM pg_tables WHERE schemaname='public' ORDER BY tablename;"
    )
    proc = _psql(container, sql)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr.decode("utf-8", errors="replace"))
        raise SystemExit("CLONE_FAIL=list_tables")
    return [line.strip() for line in proc.stdout.decode("utf-8", errors="replace").splitlines() if line.strip()]


def _dump_public_data() -> bytes:
    proc = _run(
        [
            "docker",
            "exec",
            REAL_DB_CONTAINER,
            "pg_dump",
            "-U",
            DB_USER,
            "-d",
            DB_NAME,
            "--schema=public",
            "--data-only",
            "--no-owner",
            "--no-privileges",
            "--disable-triggers",
        ]
    )
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr.decode("utf-8", errors="replace"))
        raise SystemExit("CLONE_FAIL=dump_real_public")
    return proc.stdout


def _sanitize_dump(dump: bytes) -> bytes:
    # pg_dump --disable-triggers emits ENABLE/DISABLE TRIGGER ALL statements that
    # require superuser for system FK triggers in Supabase. We remove them and
    # instead load under session_replication_role=replica.
    out: list[bytes] = []
    for line in dump.splitlines(keepends=True):
        upper = line.upper()
        if b" DISABLE TRIGGER ALL;" in upper or b" ENABLE TRIGGER ALL;" in upper:
            continue
        out.append(line)
    return b"".join(out)


def _restore_public_data(dump: bytes) -> None:
    tables = _public_tables(TEST_DB_CONTAINER)
    if not tables:
        raise SystemExit("CLONE_FAIL=test_public_empty")

    truncate_sql = (
        "BEGIN; SET session_replication_role = 'replica'; "
        "TRUNCATE TABLE " + ", ".join(tables) + " RESTART IDENTITY CASCADE; "
        "COMMIT;"
    )
    truncate = _psql(TEST_DB_CONTAINER, truncate_sql)
    if truncate.returncode != 0:
        sys.stderr.write(truncate.stderr.decode("utf-8", errors="replace"))
        raise SystemExit("CLONE_FAIL=truncate_test_public")

    payload = (
        b"BEGIN;\nSET session_replication_role = 'replica';\n"
        + _sanitize_dump(dump)
        + b"\nCOMMIT;\n"
    )
    restore = _run(
        [
            "docker",
            "exec",
            "-i",
            TEST_DB_CONTAINER,
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            DB_USER,
            "-d",
            DB_NAME,
        ],
        stdin=payload,
    )
    if restore.returncode != 0:
        sys.stderr.write(restore.stderr.decode("utf-8", errors="replace"))
        raise SystemExit("CLONE_FAIL=restore_test_public")


def _count(container: str, table: str) -> str:
    proc = _psql(container, f"SELECT COUNT(*) FROM public.{table};")
    if proc.returncode != 0:
        return "err"
    return proc.stdout.decode("utf-8", errors="replace").strip() or "0"


def main() -> int:
    dump = _dump_public_data()
    print(f"CLONE_DUMP_BYTES={len(dump)}")
    _restore_public_data(dump)

    for table in ("users", "companies", "securities", "watchlists"):
        print(f"CLONE_COUNT_{table}_real={_count(REAL_DB_CONTAINER, table)}")
        print(f"CLONE_COUNT_{table}_test={_count(TEST_DB_CONTAINER, table)}")

    print("CLONE_PUBLIC_DATA_OK=true")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
