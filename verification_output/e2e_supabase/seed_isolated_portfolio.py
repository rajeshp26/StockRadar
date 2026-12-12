#!/usr/bin/env python3
"""Seed deterministic portfolio data into the isolated E2E Supabase DB.

The running test stack must never touch the real Supabase. This script writes
only to the disposable test database container and is called after the public
clone and identity seed have completed. It gives the dashboard real holdings
and the performance chart a multi-quarter snapshot series, so account-filter
and chart specs exercise production code instead of empty-state branches.

No credentials, emails, tokens, or row values are printed. Only table names and
row counts are emitted.
"""
from __future__ import annotations

import calendar
import os
import re
import subprocess
from datetime import date, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_CONTAINER = os.environ.get("E2E_TEST_DB_CONTAINER", "supabase_db_StockerProE2E")
DB_USER = os.environ.get("E2E_DB_USER", "postgres")
DB_NAME = os.environ.get("E2E_DB_NAME", "postgres")

IMPORT_BATCH_ID = "11111111-2222-3333-4444-555555555555"
SNAPSHOT_JOB_ID = "e2e-isolated-portfolio"
FIRST_SNAPSHOT = date(2024, 1, 31)
START_BALANCES = [4000.0, 3800.0, 3600.0, 3400.0]
END_BALANCES = [7000.0, 6500.0, 6000.0, 5500.0]
START_DEPOSITS = [3200.0, 3000.0, 2800.0, 2600.0]
END_DEPOSITS = [5600.0, 5200.0, 4800.0, 4400.0]


def _psql(sql: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            TEST_CONTAINER,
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
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _must_psql(sql: str, failure: str) -> str:
    proc = _psql(sql)
    if proc.returncode != 0:
        raise SystemExit(failure + "=" + (proc.stderr.strip().splitlines() or ["psql_failed"])[-1])
    return proc.stdout.strip()


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _e2e_email() -> str:
    injected = os.environ.get("E2E_TEST_EMAIL", "").strip()
    if injected:
        return injected
    text = (ROOT / "backend" / "tests" / "e2e" / "helpers.py").read_text(encoding="utf-8")
    match = re.search(r'os\.environ\.get\("E2E_TEST_EMAIL",\s*"([^"]+)"\)', text)
    if not match:
        raise SystemExit("PORTFOLIO_SEED_FAIL=email_default_missing")
    return match.group(1)


def _user_id(email: str) -> int:
    raw = _must_psql(
        "SELECT user_id FROM public.users WHERE email=" + _quote(email) + " ORDER BY user_id LIMIT 1;",
        "PORTFOLIO_SEED_FAIL=user_lookup",
    )
    if not raw or not raw.isdigit():
        raise SystemExit("PORTFOLIO_SEED_FAIL=e2e_user_missing")
    return int(raw)


def _brokerage_id() -> int:
    raw = _must_psql(
        "SELECT brokerage_id FROM public.portfolio_brokerages "
        "WHERE is_active=true ORDER BY brokerage_id LIMIT 1;",
        "PORTFOLIO_SEED_FAIL=brokerage_lookup",
    )
    return int(raw) if raw.isdigit() else 1


def _quote_security() -> tuple[int, int]:
    raw = _must_psql(
        "SELECT c.company_id, s.security_id FROM public.companies c "
        "JOIN public.securities s ON s.company_id=c.company_id "
        "WHERE c.ticker_symbol='GSY.TO' AND UPPER(s.kind)='COMMON' "
        "ORDER BY s.security_id LIMIT 1;",
        "PORTFOLIO_SEED_FAIL=quote_security_lookup",
    )
    parts = [p for p in raw.split("|") if p]
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise SystemExit("PORTFOLIO_SEED_FAIL=quote_security_missing")
    return int(parts[0]), int(parts[1])


def _accounts(user_id: int, brokerage_id: int) -> list[int]:
    raw = _must_psql(
        "SELECT account_id FROM public.portfolio_accounts "
        "WHERE user_id=" + str(user_id) + " AND is_active=true ORDER BY account_id;",
        "PORTFOLIO_SEED_FAIL=account_lookup",
    )
    accounts = [int(line) for line in raw.splitlines() if line.strip().isdigit()]
    while len(accounts) < len(START_BALANCES):
        index = len(accounts) + 1
        account_id = _must_psql(
            "INSERT INTO public.portfolio_accounts "
            "(user_id, brokerage_id, account_external_id, account_name, account_type, currency, is_active) "
            "VALUES (" + str(user_id) + "," + str(brokerage_id) + ","
            + _quote(f"E2E-ISO-PORTFOLIO-{index}") + ","
            + _quote(f"E2E Account {index}") + ",'TFSA','CAD',true) RETURNING account_id;",
            "PORTFOLIO_SEED_FAIL=account_create",
        )
        # psql -At prints the returned tuple plus the command tag; take the
        # first line only.
        account_id = account_id.splitlines()[0].strip() if account_id else ""
        if not account_id.isdigit():
            raise SystemExit("PORTFOLIO_SEED_FAIL=account_create_shape")
        accounts.append(int(account_id))
    return accounts[: len(START_BALANCES)]


def _snapshot_dates() -> list[date]:
    today = date.today()
    dates: list[date] = []
    year, month = FIRST_SNAPSHOT.year, FIRST_SNAPSHOT.month
    while (year, month) <= (today.year, today.month):
        last_day = calendar.monthrange(year, month)[1]
        day = last_day if (year, month) < (today.year, today.month) else min(today.day, last_day)
        dates.append(date(year, month, day))
        month += 1
        if month > 12:
            month, year = 1, year + 1
    return dates


def _sql_rows(
    accounts: list[int], company_id: int, security_id: int, dates: list[date], user_id: int
) -> tuple[list[str], list[str], list[str]]:
    holding_rows: list[str] = []
    transaction_rows: list[str] = []
    snapshot_rows: list[str] = []
    last_index = max(1, len(dates) - 1)

    for slot, account_id in enumerate(accounts):
        holding_rows.append(
            f"({account_id},{company_id},'GSY.TO',100.00,30.00,3000.00,0.00,'CAD',"
            f"'2024-01-31','2024-01-31','TSX',{security_id})"
        )
        transaction_rows.append(
            f"({account_id},{company_id},'2024-01-31','Trade','BUY','GSY.TO',"
            f"'GSY.TO','CAD',100.00,30.00,0.00,-3000.00,{user_id},"
            f"{_quote(IMPORT_BATCH_ID)},'{{\"e2e\":\"isolated-portfolio\"}}'::jsonb,'e2e_isolated')"
        )

        for index, day in enumerate(dates):
            progress = index / last_index
            value = START_BALANCES[slot] + (END_BALANCES[slot] - START_BALANCES[slot]) * progress
            if index < last_index:
                value += (index % 3) * 5.0
            value = round(value, 2)
            deposits = round(
                START_DEPOSITS[slot] + (END_DEPOSITS[slot] - START_DEPOSITS[slot]) * progress, 2
            )
            cost = round(value * 0.72, 2)
            cash = round(value * 0.05, 2)
            holdings_value = round(value - cash, 2)
            snapshot_rows.append(
                f"({account_id},{_quote(day.isoformat())},{value:.2f},{holdings_value:.2f},"
                f"{cost:.2f},{cash:.2f},{deposits:.2f},'OK',{_quote(SNAPSHOT_JOB_ID)},0)"
            )

    return holding_rows, transaction_rows, snapshot_rows


def main() -> int:
    email = _e2e_email()
    user_id = _user_id(email)
    brokerage_id = _brokerage_id()
    company_id, security_id = _quote_security()
    accounts = _accounts(user_id, brokerage_id)
    dates = _snapshot_dates()

    holding_rows, transaction_rows, snapshot_rows = _sql_rows(
        accounts, company_id, security_id, dates, user_id
    )
    account_list = ",".join(str(a) for a in accounts)
    first_date = dates[0].isoformat()

    statements = [
        "BEGIN;",
        f"DELETE FROM public.portfolio_holdings WHERE account_id IN ({account_list});",
        f"DELETE FROM public.portfolio_transactions WHERE account_id IN ({account_list}) "
        f"AND import_batch_id={_quote(IMPORT_BATCH_ID)};",
        f"DELETE FROM public.portfolio_snapshots WHERE account_id IN ({account_list}) "
        f"AND snapshot_date >= {_quote(first_date)};",
        "INSERT INTO public.portfolio_holdings "
        "(account_id, company_id, symbol, quantity, average_cost, total_cost, realized_gain_loss, "
        "currency, first_purchase_date, last_transaction_date, exchange_override, security_id) VALUES "
        + ",".join(holding_rows) + ";",
        "INSERT INTO public.portfolio_transactions "
        "(account_id, company_id, transaction_date, activity_type, direction, symbol, security_name, "
        "currency, quantity, unit_price, commission, net_cash_amount, created_by_user_id, "
        "import_batch_id, raw_data, entry_source) VALUES "
        + ",".join(transaction_rows) + ";",
        "INSERT INTO public.portfolio_snapshots "
        "(account_id, snapshot_date, total_value, holdings_market_value, cost_basis, cash_balance, "
        "net_deposits, data_quality_flag, job_id, fx_unconverted_count) VALUES "
        + ",".join(snapshot_rows) + ";",
        "COMMIT;",
    ]
    _must_psql("\n".join(statements), "PORTFOLIO_SEED_FAIL=write")

    counts = _must_psql(
        "SELECT 'accounts',COUNT(*) FROM public.portfolio_accounts WHERE account_id IN (" + account_list + ") "
        "UNION ALL SELECT 'holdings',COUNT(*) FROM public.portfolio_holdings WHERE account_id IN (" + account_list + ") "
        "UNION ALL SELECT 'transactions',COUNT(*) FROM public.portfolio_transactions WHERE account_id IN (" + account_list + ") "
        "AND import_batch_id=" + _quote(IMPORT_BATCH_ID) + " "
        "UNION ALL SELECT 'snapshots',COUNT(*) FROM public.portfolio_snapshots WHERE account_id IN (" + account_list + ") "
        "AND snapshot_date >= " + _quote(first_date) + " ORDER BY 1;",
        "PORTFOLIO_SEED_FAIL=count",
    )
    print("PORTFOLIO_SEED_COUNTS_BEGIN")
    print(counts)
    print("PORTFOLIO_SEED_COUNTS_END")
    print("PORTFOLIO_SEED_OK=true")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
