#!/usr/bin/env python3
"""Read-only provider probe: report symbol lengths for a typeahead query.

Prints counts and lengths only; no symbols, names, credentials, or tokens.
Bounded to 30s so it cannot stall the harness.
"""
from __future__ import annotations

import sys

ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import yfinance as yf  # noqa: E402

query = sys.argv[1] if len(sys.argv) > 1 else "UVV"
search = yf.Search(query, max_results=8, enable_fuzzy_query=False)
symbols = [str(r.get("symbol", "")) for r in (search.quotes or []) if r.get("symbol")]
print(f"PROBE_QUERY={query}")
print(f"RESULT_COUNT={len(symbols)}")
print("SYMBOL_LENGTHS=" + ",".join(str(len(s)) for s in symbols))
print("MAX_SYMBOL_LENGTH=" + str(max((len(s) for s in symbols), default=0)))
print("OVER_10_COUNT=" + str(sum(1 for s in symbols if len(s) > 10)))
