"""Link every holding to the listing it actually holds (``security_id``).

Without this link a holding can only be priced from its issuer's company-level
slot, which is shared by two listings (a US common and its Canadian CDR). The
price job can only write a listing quote when the security is known.

Run without flags for a dry run; ``--apply`` writes.
"""
from __future__ import annotations

import sys

from database import supabase
from domain.listing_identity import provider_lookup_symbol

APPLY = "--apply" in sys.argv

CANADIAN = {"TSX", "TSXV", "NEO", "TOR", "VAN"}
CANADIAN_CODES = ["TSX", "TSXV", "NEO"]
# Symbols the provider cannot price; creating a listing for them only adds noise.
UNPRICED = {"CMA", "MPY", "MPW", "NYCB", "SOL", "TIA", "WBA"}


def _rows(query):
    out, start = [], 0
    while True:
        batch = (query.range(start, start + 999).execute().data) or []
        out.extend(batch)
        if len(batch) < 1000:
            return out
        start += 1000


def _venue_suffix(symbol: str) -> str | None:
    upper = symbol.upper()
    for suffix in ("-TO", "-NE", "-V"):
        if upper.endswith(suffix):
            return suffix
    return None


def _find(provider: str, base: str, canadian: bool) -> dict | None:
    r = supabase.table("securities").select("*").eq("provider_symbol", provider).limit(2).execute()
    if len(r.data or []) == 1:
        return r.data[0]
    exchange_filter = CANADIAN_CODES if canadian else ["NMS", "NYQ", "ASE", "PCX", "BTS", "PNK"]
    for value in (base, base.replace(".", "-")):
        r = (
            supabase.table("securities")
            .select("*")
            .eq("symbol", value)
            .in_("exchange", exchange_filter)
            .limit(2)
            .execute()
        )
        if len(r.data or []) == 1:
            return r.data[0]
    return None


def main() -> int:
    holdings = _rows(supabase.table("portfolio_holdings").select(
        "holding_id,company_id,security_id,symbol,currency,exchange_override"))
    companies = {
        int(c["company_id"]): c
        for c in _rows(supabase.table("companies").select(
            "company_id,exchange,currency"))
    }

    linked, created, unresolved = [], [], []
    for h in holdings:
        if h.get("security_id"):
            continue
        symbol = (h.get("symbol") or "").upper()
        if not symbol:
            unresolved.append((h["holding_id"], symbol, "no symbol"))
            continue
        company = companies.get(int(h["company_id"]), {})
        exchange = h.get("exchange_override") or company.get("exchange")
        suffix = _venue_suffix(symbol)
        # The holding's own currency is the strongest venue signal: a USD
        # holding must not be linked to a CAD listing just because the issuer's
        # company row carries a Canadian exchange (MSFT/TSLA do).
        currency = (h.get("currency") or "").upper()
        canadian = bool(suffix) or (currency != "USD" and exchange in CANADIAN)
        base = symbol
        if suffix:
            base = symbol[: -len(suffix)]
        provider = provider_lookup_symbol(symbol, exchange)

        found = _find(provider, base, canadian)
        if found:
            linked.append((h["holding_id"], symbol, found["security_id"], found.get("provider_symbol")))
            if APPLY:
                supabase.table("portfolio_holdings").update(
                    {"security_id": found["security_id"]}
                ).eq("holding_id", h["holding_id"]).execute()
            continue

        if symbol in UNPRICED:
            unresolved.append((h["holding_id"], symbol, "known unpriced"))
            continue

        created.append((h["holding_id"], symbol, provider, exchange))
        if APPLY:
            ins = supabase.table("securities").insert({
                "company_id": int(h["company_id"]),
                "symbol": base,
                "provider_symbol": provider,
                "exchange": "NMS" if not canadian else (exchange or "TSX"),
                "kind": "COMMON",
                "currency": company.get("currency") or ("CAD" if canadian else "USD"),
                "provenance": "holding_backfill",
            }).execute()
            if ins.data:
                supabase.table("portfolio_holdings").update(
                    {"security_id": ins.data[0]["security_id"]}
                ).eq("holding_id", h["holding_id"]).execute()

    print(f"APPLY={APPLY}")
    print(f"  already linked / to link : {len(linked)}")
    for row in linked[:10]:
        print(f"    holding {row[0]} {row[1]:<10} -> security {row[2]} ({row[3]})")
    print(f"  listings to create       : {len(created)}")
    for row in created[:20]:
        print(f"    holding {row[0]} {row[1]:<10} -> create {row[2]} ex={row[3]}")
    print(f"  unresolved               : {len(unresolved)}")
    for row in unresolved[:20]:
        print(f"    holding {row[0]} {row[1]:<10} ({row[2]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
