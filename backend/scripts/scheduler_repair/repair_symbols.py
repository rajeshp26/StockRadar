"""Repair the catalogue and holdings of broker-notation Canadian symbols.

A. every held TSX/TSXV/NEO listing gets a `securities` row with the correct
   provider symbol, `companies.exchange` is set, and `portfolio_holdings` is
   linked to that listing;
B. duplicate CDR companies created by an older import (``AAPL-TO`` next to
   ``AAPL``) are retired onto the existing CDR security;
C. companies that resolve to the *same* listing (a legacy no-suffix ticker and
   the broker's hyphenated one, e.g. ``ENB`` and ``ENB-TO``) are merged, so one
   provider symbol is not split across two company rows.

Run without flags for a dry run. ``--apply`` performs the changes. A JSON backup
must exist first (backup.py).
"""
from __future__ import annotations

import sys

from database import supabase
from domain.listing_identity import provider_lookup_symbol

APPLY = "--apply" in sys.argv

VENUE_SUFFIXES = ("-TO", "-NE", "-V")
VENUE_BY_SUFFIX = {"-TO": "TSX", "-NE": "NEO", "-V": "TSXV"}
CANADIAN_EXCHANGES = {"TSX", "TSXV", "NEO", "TOR", "VAN"}
CANADIAN_SECURITY_EXCHANGES = ["TSX", "TSXV", "NEO"]


def _rows(query):
    out, start = [], 0
    while True:
        batch = (query.range(start, start + 999).execute().data) or []
        out.extend(batch)
        if len(batch) < 1000:
            return out
        start += 1000


def _base_symbol(symbol: str) -> str:
    upper = symbol.upper()
    for suffix in VENUE_SUFFIXES:
        if upper.endswith(suffix):
            return upper[: -len(suffix)]
    return upper


def _venue(symbol: str) -> str | None:
    upper = symbol.upper()
    for suffix, venue in VENUE_BY_SUFFIX.items():
        if upper.endswith(suffix):
            return venue
    return None


def _find_security(base: str, provider: str) -> dict | None:
    """Find an existing listing, but never a US listing of the same base ticker.

    Matching ``symbol`` alone collapsed TSX listings onto their US namesakes
    (AQN-TO -> the NYSE AQN), so the symbol fallback is restricted to Canadian
    venues.
    """
    r = supabase.table("securities").select("*").eq("provider_symbol", provider).limit(1).execute()
    if r.data:
        return r.data[0]
    for value in (base, base.replace(".", "-")):
        r = (
            supabase.table("securities")
            .select("*")
            .eq("symbol", value)
            .in_("exchange", CANADIAN_SECURITY_EXCHANGES)
            .limit(1)
            .execute()
        )
        if r.data:
            return r.data[0]
    return None


def _find_cdr(base: str, exclude_company_id: int) -> dict | None:
    r = (
        supabase.table("securities")
        .select("*")
        .eq("symbol", base)
        .eq("kind", "CDR")
        .limit(5)
        .execute()
    )
    for row in r.data or []:
        if int(row["company_id"]) != int(exclude_company_id):
            return row
    return None


def _security_by_id(security_id: int) -> dict | None:
    r = supabase.table("securities").select("*").eq("security_id", security_id).limit(1).execute()
    return r.data[0] if r.data else None


def _merge_company(src: int, dst: int, security_id: int | None) -> str:
    """Re-point holdings and the event log, then delete the source company."""
    update = {"company_id": dst}
    if security_id:
        update["security_id"] = security_id
    supabase.table("portfolio_holdings").update(update).eq("company_id", src).execute()

    events = _rows(supabase.table("portfolio_events").select("id,data"))
    moved = 0
    for ev in events:
        data = ev.get("data") or {}
        if str(data.get("company_id")) != str(src):
            continue
        data["company_id"] = dst
        supabase.table("portfolio_events").update({"data": data}).eq("id", ev["id"]).execute()
        moved += 1

    references = {
        "holdings": len(_rows(supabase.table("portfolio_holdings")
                              .select("holding_id").eq("company_id", src))),
    }
    for table in ("watchlist_items", "portfolio_transactions"):
        try:
            references[table] = len(_rows(supabase.table(table).select("*").eq("company_id", src)))
        except Exception:
            references[table] = 0
    if any(references.values()):
        return f"KEPT (still referenced) {references}"
    supabase.table("companies").delete().eq("company_id", src).execute()
    return f"deleted; events re-pointed={moved}"


def main() -> int:
    holdings = _rows(supabase.table("portfolio_holdings").select(
        "holding_id,account_id,company_id,security_id,symbol,exchange_override,quantity"))
    companies = {
        int(c["company_id"]): c
        for c in _rows(supabase.table("companies").select(
            "company_id,ticker_symbol,exchange,security_type,currency"))
    }

    by_company: dict[int, dict] = {}
    for h in holdings:
        cid = h.get("company_id")
        if cid and (cid not in by_company or (not by_company[cid].get("security_id") and h.get("security_id"))):
            by_company[cid] = h

    to_catalogue, to_retire, skipped = [], [], []
    for cid, h in sorted(by_company.items()):
        symbol = (h.get("symbol") or "").upper()
        base = _base_symbol(symbol)
        venue = _venue(symbol)
        company = companies.get(cid, {})
        exchange = venue or ("TSX" if (company.get("exchange") in CANADIAN_EXCHANGES) else None)
        if not exchange:
            continue
        cdr = _find_cdr(base, cid)
        if cdr and venue:
            to_retire.append((cid, symbol, base, cdr))
            continue
        if not venue:
            existing = _find_security(base, provider_lookup_symbol(symbol, exchange))
            if not existing:
                skipped.append((cid, symbol))
                continue
            to_catalogue.append((cid, symbol, exchange, existing.get("provider_symbol"), existing))
            continue
        provider = provider_lookup_symbol(symbol, venue)
        existing = _find_security(base, provider)
        to_catalogue.append((cid, symbol, venue, provider, existing))

    print("=" * 78)
    print(f"A. CATALOGUE  ({len(to_catalogue)} held Canadian listings)")
    print("=" * 78)
    new_rows = 0
    for cid, symbol, exchange, provider, existing in to_catalogue:
        if existing:
            print(f"  company {cid:<5} {symbol:<12} -> existing security "
                  f"{existing['security_id']} ({existing.get('provider_symbol')})")
            if APPLY:
                supabase.table("portfolio_holdings").update(
                    {"security_id": existing["security_id"]}
                ).eq("company_id", cid).is_("security_id", "null").execute()
                if companies.get(cid, {}).get("exchange") not in CANADIAN_EXCHANGES:
                    supabase.table("companies").update({"exchange": exchange}).eq(
                        "company_id", cid).execute()
        else:
            new_rows += 1
            print(f"  company {cid:<5} {symbol:<12} -> CREATE {provider:<12} ex={exchange}")
            if APPLY:
                created = supabase.table("securities").insert({
                    "company_id": cid,
                    "symbol": _base_symbol(symbol),
                    "provider_symbol": provider,
                    "exchange": exchange,
                    "kind": "COMMON",
                    "currency": "CAD",
                    "provenance": "scheduler_repair",
                }).execute()
                if created.data:
                    supabase.table("portfolio_holdings").update(
                        {"security_id": created.data[0]["security_id"]}
                    ).eq("company_id", cid).is_("security_id", "null").execute()
                supabase.table("companies").update({"exchange": exchange}).eq(
                    "company_id", cid).execute()

    print()
    print(f"  skipped (no Canadian listing to link, no venue suffix): {len(skipped)}")
    for cid, symbol in skipped:
        print(f"    company {cid:<5} {symbol}")

    print()
    print("=" * 78)
    print(f"B. RETIRE DUPLICATE CDR COMPANIES  ({len(to_retire)})")
    print("=" * 78)
    for cid, symbol, base, cdr in to_retire:
        target = int(cdr["company_id"])
        print(f"  duplicate {cid:<5} {symbol:<10} -> company {target} "
              f"security {cdr['security_id']} ({cdr.get('provider_symbol')})")
        if APPLY:
            print(f"    {_merge_company(cid, target, cdr['security_id'])}")

    # C. Merge companies that resolve to the same listing (ENB + ENB-TO).
    resolved: dict[str, list[int]] = {}
    holders = _rows(supabase.table("portfolio_holdings").select(
        "company_id,symbol,security_id,exchange_override"))
    for h in holders:
        cid = h.get("company_id")
        if not cid:
            continue
        provider = None
        if h.get("security_id"):
            sec = _security_by_id(int(h["security_id"]))
            provider = (sec or {}).get("provider_symbol")
        if not provider:
            provider = provider_lookup_symbol(
                h.get("symbol") or "", h.get("exchange_override")
            )
        resolved.setdefault(provider, []).append(int(cid))

    # Watchlist-only companies can share a listing with a held one (a legacy
    # "ENB" beside the broker's "ENB-TO"); include them or the merge misses it.
    try:
        watch = _rows(
            supabase.table("watchlist_items").select(
                "company_id, security_id, companies(ticker_symbol, exchange)"
            )
        )
    except Exception:
        watch = []
    for row in watch:
        cid = row.get("company_id")
        if not cid:
            continue
        provider = None
        if row.get("security_id"):
            sec = _security_by_id(int(row["security_id"]))
            provider = (sec or {}).get("provider_symbol")
        if not provider:
            co = row.get("companies") or {}
            provider = provider_lookup_symbol(co.get("ticker_symbol") or "", co.get("exchange"))
        if provider:
            resolved.setdefault(provider, []).append(int(cid))

    merges = []
    for provider, cids in sorted(resolved.items()):
        unique = sorted(set(cids))
        if len(unique) < 2:
            continue
        owner = (
            supabase.table("securities")
            .select("company_id,security_id")
            .eq("provider_symbol", provider)
            .limit(1)
            .execute()
        )
        if owner.data and int(owner.data[0]["company_id"]) in unique:
            canonical = int(owner.data[0]["company_id"])
            security_id = owner.data[0]["security_id"]
        else:
            canonical, security_id = unique[0], None
        merges.append((canonical, unique, provider, security_id))

    print()
    print("=" * 78)
    print(f"C. MERGE COMPANIES SHARING ONE LISTING  ({len(merges)} groups)")
    print("=" * 78)
    for canonical, cids, provider, security_id in merges:
        others = [c for c in cids if c != canonical]
        print(f"  {provider:<12} canonical={canonical} <- {others}")
        if APPLY:
            for cid in others:
                print(f"    {cid}: {_merge_company(cid, canonical, security_id)}")

    print()
    print(f"APPLY={APPLY}  new securities rows={new_rows}  cdr retirements={len(to_retire)} "
          f"merge groups={len(merges)}")
    if not APPLY:
        print("Dry run. Re-run with --apply to write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
