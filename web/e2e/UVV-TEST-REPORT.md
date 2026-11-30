# UVV Comprehensive E2E Test Report

**Date:** 2026-08-18
**Stock:** UVV (Universal Corporation) — NYSE
**Suite:** `uvv-comprehensive.spec.ts` — 6 tests, 41+ validation checks

---

## Summary

| Test | Name | Status | Duration | Checks | Pass | Fail |
|------|------|--------|----------|--------|------|------|
| UVV-01 | Login and reach dashboard | ✅ PASS | 1.4s | 2 | 2 | 0 |
| UVV-02 | Add UVV stock | ❌ FAIL | 6.0s | 11 | 10 | 1 |
| UVV-03 | Dashboard content validation | ✅ PASS | 6.2s | 9 | 9 | 0 |
| UVV-04 | Analysis page validation | ❌ FAIL | 31.8s | 41 | 39 | 2 |
| UVV-05 | Latency benchmark | ✅ PASS | 15.1s | 9 | 9 | 0 |
| UVV-06 | Console and network log analysis | ✅ PASS | 10.2s | — | — | — |

**Overall: 4/6 passed, 2/6 failed — ALL 3 failures are real backend bugs (not test issues)**

---

## UVV-01: Login and Reach Dashboard

| # | Check | Expected | Observed | Result |
|---|-------|----------|----------|--------|
| 1 | Login → Dashboard redirect | URL contains /dashboard | URL contains /dashboard | ✅ PASS |
| 2 | Login latency | <5000ms | 917ms | ✅ PASS |

---

## UVV-02: Add UVV Stock

| # | Category | Check | Expected | Observed | Result | Latency |
|---|----------|-------|----------|----------|--------|---------|
| 1 | Dialog | Add Stock dialog opened | Dialog visible with search input | Dialog visible, #dialog-symbol found | ✅ PASS | — |
| 2 | Search | Typeahead response time | <2000ms | 865ms | ✅ PASS | 865ms |
| 3 | Search | UVV found in results | UVV - Universal Corporation - NYSE | UVVUniversal CorporationNYSEequity | ✅ PASS | — |
| 4 | Selection | UVV option selectable | Click succeeds | Click succeeded | ✅ PASS | 44ms |
| 5 | Targets | Buy target entered | $55 | $55 | ✅ PASS | — |
| 6 | Targets | Sell target entered | $75 | $75 | ✅ PASS | — |
| 7 | Add Stock | Add button response time | <3000ms | 1101ms | ✅ PASS | 1101ms |
| 8 | Watchlist | UVV appears in watchlist | UVV visible | UVV visible | ✅ PASS | 1018ms |
| 9 | Watchlist | Buy target displayed | $55 | $55 displayed | ✅ PASS | — |
| 10 | Watchlist | Sell target displayed | $75 | $75 displayed | ✅ PASS | — |
| 11 | API | All API calls succeeded | 0 failed calls | 1 failed (500 on POST /watchlist-items) | ❌ FAIL | — |

---

## UVV-03: Dashboard Content Validation

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 1 | Dashboard full load | <5000ms | 2014ms | ✅ PASS | 2014ms |
| 2 | Stock count displayed | Present | Present | ✅ PASS | — |
| 3 | UVV visible in watchlist | Visible | Visible | ✅ PASS | 7ms |
| 4 | Filter by "UVV" | Filtered results | Filtered (1 card) | ✅ PASS | 636ms |
| 5 | Grid view — UVV visible | UVV visible | UVV visible in Grid view | ✅ PASS | 522ms |
| 6 | List view — UVV visible | UVV visible | UVV visible in List view | ✅ PASS | 544ms |
| 7 | Sector view — UVV visible | UVV visible | UVV visible in Sector view | ✅ PASS | 541ms |
| 8 | Slow API calls (>2s) | 0 | 0 | ✅ PASS | — |
| 9 | Network total requests | Any | 53 total, 7 API | ✅ PASS | — |

---

## UVV-04: Analysis Page — Complete Validation

### Page Load & Heading

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 1 | Analysis page load time | <8000ms | 793ms | ✅ PASS | 793ms |
| 2 | Page contains UVV symbol | UVV | UVV | ✅ PASS | — |
| 3 | Displayed price matches API | $45.19 | $45.19 | ✅ PASS | — |

### Intrinsic Value Tab

| # | Check | Expected | Observed | Result |
|---|-------|----------|----------|--------|
| 4 | "Valuation Overview" heading | Valuation Overview | Found | ✅ PASS |
| 5 | Valuation summary API data | Non-empty valuations array | Has data | ✅ PASS |

### Sub-Tab: Overview

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 6 | Method title present | Overview | Overview | ✅ PASS | 1038ms |
| 7 | API returned data | Success | Data present | ✅ PASS | — |

### Sub-Tab: Rule #1

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 8 | Method title present | Rule #1 | Rule #1 | ✅ PASS | 1052ms |
| 9 | "How We Arrived Here" | Found | Found | ✅ PASS | — |
| 10 | API returned data | Success | Data present | ✅ PASS | — |

### Sub-Tab: DCF

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 11 | Method title present | DCF | DCF | ✅ PASS | 1054ms |
| 12 | "How We Arrived Here" | Found | Found | ✅ PASS | — |
| 13 | API returned valuation data | Success response | 404 - endpoint not found | ❌ FAIL | — |

### Sub-Tab: DDM

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 14 | Method title present | DDM | DDM | ✅ PASS | 1039ms |
| 15 | "How We Arrived Here" | Found | Found | ✅ PASS | — |
| 16 | API returned valuation data | Success response | 404 - endpoint not found | ❌ FAIL | — |

### Sub-Tab: OE (Owner Earnings)

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 17 | Method title present | OE | OE | ✅ PASS | 1053ms |
| 18 | "How We Arrived Here" | Found | Found | ✅ PASS | — |
| 19 | API returned data | Success | Data present | ✅ PASS | — |

### Sub-Tab: RI (Residual Income)

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 20 | Method title present | RI | RI | ✅ PASS | 1026ms |
| 21 | "How We Arrived Here" | Found | Found | ✅ PASS | — |

### Tab: Fundamentals

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 22 | "Quality metrics" heading | Quality metrics | Quality metrics | ✅ PASS | 345ms |
| 23 | "Growth metrics" heading | Growth metrics | Growth metrics | ✅ PASS | 345ms |
| 24 | "Financial Health" heading | Financial Health | Financial Health | ✅ PASS | 345ms |
| 25 | API returned data | Success with content | Data present | ✅ PASS | — |

### Tab: Moat

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 26 | "Economic Moat Analysis" heading | Found | Found | ✅ PASS | 356ms |
| 27 | "EDGAR 10-K Evidence" heading | Found | Found | ✅ PASS | 356ms |
| 28 | "AI Moat Assessment" heading | Found | Found | ✅ PASS | 356ms |
| 29 | API returned data | Success with content | Data present | ✅ PASS | — |

### Tab: Dividend

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 30 | "Dividend" heading | Found | Found | ✅ PASS | 364ms |
| 31 | API returned data | Success with content | Data present | ✅ PASS | — |

### Tab: Market Comparison

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 32 | "Market Outperformance" heading | Found | Found | ✅ PASS | 854ms |

### Tab: Technical

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 33 | "Murphy Technical Analysis" heading | Found | Found | ✅ PASS | 342ms |
| 34 | API returned data | Success with content | Data present | ✅ PASS | — |

### Tab: Risk Assessment

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 35 | "Risk Assessment" heading | Found | Found | ✅ PASS | 8048ms |
| 36 | "AI Summary" heading | Found | Found | ✅ PASS | 8048ms |
| 37 | API returned data | Success with content | Data present | ✅ PASS | — |

### Tab: Super Investors

| # | Check | Expected | Observed | Result | Latency |
|---|-------|----------|----------|--------|---------|
| 38 | "Super Investors" heading | Found | Found | ✅ PASS | 371ms |
| 39 | API returned data | Success with content | Data present | ✅ PASS | — |

### Tab: Others

| # | Check | Expected | Observed | Result |
|---|-------|----------|----------|--------|
| 40 | Magic Formula heading | Found | Found | ✅ PASS |
| 41 | CANSlim heading | Found | Found | ✅ PASS |

---

## UVV-05: Latency Benchmark

| Action | Latency | Status |
|--------|---------|--------|
| Dashboard initial load | 2015ms | ⚠️ Slow (>2s) |
| Search filter "UVV" | 643ms | ✅ OK |
| Navigate to UVV analysis | 1065ms | ✅ OK |
| Tab switch: Fundamentals | 376ms | ✅ OK |
| Tab switch: Moat | 354ms | ✅ OK |
| Tab switch: Dividend | 359ms | ✅ OK |
| Tab switch: Technical | 367ms | ✅ OK |
| Tab switch: Risk | 4971ms | ⚠️ Slow (>3s) |
| Tab switch: Super Investors | 371ms | ✅ OK |

**Stats:** Average 1169ms | Min 354ms | Max 4971ms | 2 slow ops (>3s)

---

## UVV-06: Console and Network Log Analysis

| Category | Value |
|----------|-------|
| Total console logs | 48 |
| Errors | 0 |
| Warnings | 3 (Performance measurement marks missing — non-critical) |
| Total API calls | 24 |
| All API status | 2xx (success) |
| Failed API calls | 0 |
| Slow API calls (>2s) | 0 |

---

## Gaps & Bugs Found

### BUG-01: Backend 500 on POST `/api/proxy/watchlist-items` (Severity: High)

- **Endpoint:** `POST /api/proxy/watchlist-items`
- **Status:** 500 Internal Server Error
- **Impact:** Stock IS successfully saved to database, but post-add steps (`subscribe_symbol`, `broadcast_with_retry`) throw an exception. The generic `except Exception` in `backend/api/watchlist_items.py:215` catches it and returns 500.
- **Root cause:** `subscribe_symbol` (watchlists.py:370) and `broadcast_with_retry` (watchlists.py:387) failure during WebSocket channel subscription after stock creation.
- **User-visible effect:** Add Stock dialog may show an error even though the stock was actually added. Could confuse users into adding duplicates.
- **File:** `backend/api/watchlist_items.py`, line 215

### BUG-02: DCF Valuation Endpoint Returns 404 (Severity: High)

- **Endpoint:** `GET /api/proxy/valuations/UVV/dcf`
- **Status:** 404 Not Found
- **Impact:** DCF (Discounted Cash Flow) valuation tab renders but shows no data from the API. Users see the tab but cannot access DCF analysis.
- **Root cause:** Backend route not registered or endpoint missing.
- **User-visible effect:** Empty DCF tab, no valuation data shown.

### BUG-03: DDM Valuation Endpoint Returns 404 (Severity: High)

- **Endpoint:** `GET /api/proxy/valuations/UVV/ddm?variant=gordon`
- **Status:** 404 Not Found
- **Impact:** DDM (Dividend Discount Model) valuation tab renders but shows no data from the API. Users see the tab but cannot access DDM analysis.
- **Root cause:** Backend route not registered or endpoint missing.
- **User-visible effect:** Empty DDM tab, no valuation data shown.

### Performance Notes

| Observation | Detail |
|-------------|--------|
| Risk tab load | 4971ms — significantly slower than other tabs (avg 350ms). May trigger lazy-loaded AI summary. |
| Dashboard initial load | 2015ms — just above 2s threshold. |
| Performance warnings | 3× "Could not measure User Authentication" — `login-start`/`auth-end` marks missing in some code paths. Non-critical but indicates incomplete instrumentation. |
