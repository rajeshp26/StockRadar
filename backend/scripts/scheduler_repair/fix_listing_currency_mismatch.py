"""Re-link holdings whose listing currency contradicts the holding currency.

A USD holding must not point at a CAD listing (or a CDR). The first backfill
used the company's exchange as the venue hint, and two CDR company rows carry
``exchange='TSX'``, so ``MSFT``/``TSLA`` held in a USD account were linked to
``MSFT.NE``/``TSLA.NE``. The quote is then the CDR price, ~7x below the US one.

Dry run by default; ``--apply`` writes.
"""
from __future__ import annotations

import sys

from database import supabase

APPLY = "--apply" in sys.argv

US_VENUES = ["NMS", "NYQ", "ASE", "PCX", "BTS", "PNK", "OID"]


def _rows(query):
    out, start = [], 0
    while True:
        batch = (query.range(start, start + 999).execute().data) or []
        out.extend(batch)
        if len(batch) < 1000:
            return out
        start += 1000


def main() -> int:
    holdings = _rows(supabase.table("portfolio_holdings").select(
        "holding_id,account_id,company_id,security_id,symbol,currency"))
    securities = {
        int(s["security_id"]): s
        for s in _rows(supabase.table("securities").select(
            "security_id,company_id,symbol,provider_symbol,exchange,currency,kind"))
    }

    fixes, unresolved = [], []
    for h in holdings:
        sid = h.get("security_id")
        if not sid:
            continue
        sec = securities.get(int(sid))
        if not sec:
            continue
        if (h.get("currency") or "").upper() == "USD" and (sec.get("currency") or "").upper() != "USD":
            candidates = [
                s for s in securities.values()
                if s.get("company_id") == h.get("company_id")
                and (s.get("symbol") or "").upper() == (sec.get("symbol") or "").upper()
                and (s.get("currency") or "").upper() == "USD"
                and (s.get("kind") or "").upper() != "CDR"
                and (s.get("exchange") or "").upper() in US_VENUES
            ]
            if candidates:
                target = sorted(candidates, key=lambda s: s["security_id"])[0]
                fixes.append((h, sec, target))
            else:
                unresolved.append((h, sec))

    print(f"APPLY={APPLY}  mismatched USD holdings: {len(fixes)}  unresolved: {len(unresolved)}")
    for h, sec, target in fixes:
        print(f"  acct={h['account_id']} {h['symbol']:<6} holding {h['holding_id']}: "
              f"{sec['provider_symbol']}({sec.get('currency')}) -> "
              f"{target['provider_symbol']}({target.get('currency')})")
        if APPLY:
            supabase.table("portfolio_holdings").update(
                {"security_id": target["security_id"]}
            ).eq("holding_id", h["holding_id"]).execute()
    for h, sec in unresolved:
        print(f"  UNRESOLVED acct={h['account_id']} {h['symbol']}: no USD listing beside "
              f"{sec.get('provider_symbol')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
