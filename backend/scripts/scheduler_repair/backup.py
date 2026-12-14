"""Read-only backup of every row a data repair may touch.

Writes timestamped JSON outside the source tree (portfolio data is personal and
must not be committed). Override with ``--out <dir>``.
"""
import json
import os
import sys
import tempfile
from datetime import datetime

from database import supabase

STAMP = datetime.now().strftime("%Y%m%dT%H%M%S")
if "--out" in sys.argv:
    OUT = sys.argv[sys.argv.index("--out") + 1]
else:
    OUT = os.path.join(tempfile.gettempdir(), "stockerpro_backups", STAMP)
os.makedirs(OUT, exist_ok=True)


def dump(name, query, page=1000):
    rows, start = [], 0
    while True:
        r = query.range(start, start + page - 1).execute()
        batch = r.data or []
        rows.extend(batch)
        if len(batch) < page:
            break
        start += page
    path = os.path.join(OUT, f"{name}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2, default=str)
    print(f"  {name:<26} {len(rows):>6} rows -> {path}")
    return len(rows)


print(f"BACKUP -> {OUT}")
dump("companies_dash", supabase.table("companies").select("*").like("ticker_symbol", "%-%"))
dump("companies_all", supabase.table("companies").select(
    "company_id,ticker_symbol,exchange,security_type,currency,cdr_ratio"))
dump("portfolio_holdings", supabase.table("portfolio_holdings").select("*"))
dump("securities", supabase.table("securities").select("*"))
dump("current_market_data", supabase.table("current_market_data").select("*"))
dump("portfolio_transactions", supabase.table("portfolio_transactions").select("*"))
# Events carry company_id inside the JSON payload; a replay would re-create the
# duplicate companies if these are not captured.
dump("portfolio_events", supabase.table("portfolio_events").select("*"))
print("BACKUP COMPLETE")
