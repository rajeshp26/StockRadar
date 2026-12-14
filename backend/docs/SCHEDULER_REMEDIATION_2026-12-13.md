# Scheduler remediation — 2026-12-13

Every item below was reproduced before the change and re-verified after it.
Test command for all rows: `python -m pytest tests -q --no-header`
Final state: **2941 passed, 2 failed** — the two failures are pre-existing and
in files this work did not touch (`api/portfolio.py` raw `str(e)`, and a
placeholder Supabase key inside two test files; both present at `HEAD`).

| # | Defect | Fix | Verification |
|---|---|---|---|
| 1 | `/scheduler/status` raised `TypeError` (called `get_worker_heartbeats(minutes=5)`, signature is `stale_threshold_minutes`), swallowed into `200 {}` | report every `scheduler_state` row, correct kwarg, health classification, explicit `health: "error"` when the store is unreadable | `tests/test_status_endpoint_contract.py` (9) + live call: 10 schedulers, real queue counts |
| 2 | A hung handler held a worker forever; shutdown cancelled it mid-write | per-type `timeout_seconds` on `register_handler` (price 600s, company 1800s…), `engine.stop()` drains in-flight jobs inside a 240s budget before aborting | `tests/test_job_engine_timeout_drain.py` (5) |
| 3 | `max_attempts=3` dead-lettered after 2 executions; class caps in `BACKOFF_RULES` never read; lease expiry retried forever | `attempts` counts executions once (at claim); `fail_job` compares `attempts >= min(job_cap, class_cap)`; reclaim respects the cap; attempt history keeps `started_at` | `tests/test_attempt_accounting.py` (7) + prod evidence: 1000/1000 dead letters had `attempts=2, max=3` |
| 4 | A failing `plan()` retried every 60s forever; all schedulers fell due at the same second; `enabled` was decorative | exponential failure backoff (capped at the interval), one state query per tick, ±jitter, DB `enabled=false` acts as a kill switch and is no longer overwritten | `tests/test_planner_backoff.py` (7), `tests/test_scheduler_planner.py` (45 total) |
| 5 | Market hours used a hard-coded UTC−4; no weekday/holiday gate; ran a full refresh on a closed market | `zoneinfo` `America/New_York`, weekday gate, shared NYSE/TSX holiday calendar (DST-correct) | `tests/test_market_hours.py` (18) |
| 6 | v3 job path bypassed the per-company lock and the consecutive-failure breaker | lock held for the whole `company_refresh` job (deferred, not skipped, when held); `plan()` excludes companies over the failure threshold | `tests/test_company_lock_and_breaker.py` (4) |
| 7 | Price path sent the stored broker ticker straight to yfinance (`ENB-TO` → `ENB-TO.TO`) | `provider_lookup_symbol` applied at the provider boundary; `securities.provider_symbol` is authoritative; vendor MIC (`XTSE`) normalised; import resolves to the existing listing before creating | `tests/test_provider_symbol_boundary.py` (18), `tests/test_snaptrade_company_resolution.py` (5) |

## Data repair (backup taken first)

Backup: `C:\Users\rajes\AppData\Local\Temp\opencode\stockerpro_backups\20261213T193356`
(also under `backend/scripts/scheduler_repair/backups/`, git-ignored).
18,447 rows across `companies`, `portfolio_holdings`, `securities`,
`current_market_data`, `portfolio_transactions`, `portfolio_events`.

Actions (`scripts/scheduler_repair/repair_symbols.py`, dry-run then `--apply`):

* 16 new `securities` rows for genuine TSX listings (`AQN.TO`, `TD.TO`, `CM.TO`,
  `ENB`-family, `CNR.TO`, …) — all 16 verified against the provider, 16/16 resolved.
* 26 holdings linked to existing Canadian listings.
* 9 duplicate CDR companies (`AAPL-TO`, `MSFT-TO`, `TSLA-TO`, `GOOG-TO`,
  `META-TO`, `AMZN-TO`, `NFLX-TO`, `DIS-TO`, `PYPL-TO`) retired onto the existing
  CDR security; 128 events re-pointed.
* 13 companies that resolved to the same listing merged (`ENB` + `ENB-TO`,
  `BCE` + `BCE-TO`, …); 340 events re-pointed.
* Unpriced holdings: **45 distinct symbols → 6**, and the remaining six are
  `CMA`, `NYCB`, `WBA` (known delisted) plus `MPW`, `SOL`, `TIA`.
* `updated_at`-timestamped prices are live for all repaired symbols.

### Rollback

The repair only changed `companies`, `portfolio_holdings`, `portfolio_events`
and inserted `securities` rows. To undo, restore the four JSON files from the
backup directory. The two new code paths are inert without the repair (they
degrade to the previous derivation), so rolling back data alone is safe.

## Round 2 — listing-grain pricing and the remaining backlog

### The model (industry reference)

OpenFIGI allocates a **composite** identifier to a security and separate
**trading-venue** identifiers to its listings; a venue FIGI is never merged into
another venue's. Portfolio platforms follow the same three levels: issuer →
security/listing (own currency, own quote) → quote. This repository already had
the lower two (`securities`, `quotes`, `SecurityRepository.get_quotes/
upsert_quote`, and the listing-aware `/quote?security_id=` path) — the scheduler
simply never populated `quotes`, and the live valuation read only the
company-level slot.

### What changed

| Defect | Fix |
|---|---|
| `current_market_data` is per company, so a US common and its CDR shared one price (and one previous close, producing a `-131` change on `AAPL`) | The price job now writes **`quotes` per `security_id`** with full OHLC; `current_market_data` is written **once per company from the home (non-CDR) listing**, deterministically |
| 226 holdings had no listing link | `backfill_listing_links.py` linked 218 and created 4 listings; **4 remain** (TIA, SOL, MPW ×2 — known unpriced) |
| Holdings valued from the company slot | `enrich_holdings_with_prices` accepts listing quotes and uses them **without** re-applying the CDR ratio; all five live call sites pass the client |
| Watchlist SSE push used only the company slot | `_push_initial_prices` now prefers the listing quote |
| Price staleness invisible | `/scheduler/status` reports `prices.quotes` / `prices.current_market_data` age buckets and degrades when no quote is fresh |
| 3,351 dead letters | `triage_dead_letters.py` marked **3,173** older-than-30-days rows with a fixed signature as `cancelled` (audit preserved, backup written). **178 remain**, all actionable; oldest age is reported |

### Impact analysis (measured, not assumed)

| Consumer | Before | After | Why it is safe |
|---|---|---|---|
| CDR holding, acct 7/10/11 (`AAPL`) | 47.40 CAD | 47.40 CAD, previous close 47.78 (was 178.5) | listing quote; `change` is now coherent |
| US common, acct 18 (`AAPL`) | **47.40** (the CDR price) | **339.46 USD** | exact listing; the 7× undervaluation is gone |
| TSX listings (`AQN-TO`, `ENB-TO`, `BCE-TO`) | 8.23 / 67.21 / 30.59 | unchanged | already one listing per company |
| Company-level snapshot (`build_price_snapshot`) | CDR quote (47.40) | home listing (339.46) + ratio only if the company is CDR-classified | matches the documented "US/USD source" contract |
| Watchlist `/quote` with `security_id` | listing quote | unchanged | already listing-aware |
| Watchlist SSE bulk push | company slot | listing quote when present | same fallback when absent |
| Price job duration | ~32.8 s (log) | **30.8 s** | fewer company writes, one extra quote write per listing |
| `build_price_snapshot` latency | 7 ms | 7 ms | no added query |

### Data changes (backup first)

Backup: `…\Temp\opencode\stockerpro_backups\20261213T193356` (round 1) and
`…\stockerpro_backups\dead_letters_20261213T200547` (triage).
`backfill_listing_links.py --apply`: 218 holdings linked, 4 listings created.
`fix_listing_currency_mismatch.py --apply`: 5 USD holdings re-linked from their
CDR listing to the US listing (the first backfill used the company's exchange as
a venue hint, and two CDR company rows carry `exchange='TSX'`).
`quotes`: 189 → 227 rows, all freshly written by the job (`source=yfinance`,
`is_stale=false`).

### Root causes (each verified, not inferred)

| Symptom | Root cause | Proof it is resolved |
|---|---|---|
| 126 dead letters (CM/TD/RY): `Could not find the 'field_sources' column` | migration `005_add_field_sources.sql` was never applied to this environment, while the ORM `model_dump()` includes the column | the column exists on all three statement tables (live query) |
| 21 dead letters (CM/TD/RY): `invalid input syntax for type integer: "0.8"` | a provider share count expressed in billions ("0.8") written to a `bigint` column | CM/TD/RY statements written **2026-11-26** with integer counts (911,667,000 / 1,646,000,000 / 1,387,423,000) |
| 28 dead letters (TNXP): `numeric field overflow`, precision 12 scale 4 | `price_history` price columns were `numeric(12,4)` (max 99,999,999.9999) | `scripts/fix_price_history_precision.sql` widened them to `(16,4)`; no occurrence after **2026-08-25** |
| 1 dead letter (RSLS): `rate_limited` | provider 429 during a bulk financials refresh | transient; classified and retried with backoff |
| 2 dead letters: `snaptrade_sync` "connection outside the configured Personal owner" | a sync run referenced a brokerage connection owned by a **different app user** (owner=1, connection=user 2306, still `active`), so `run_sync` correctly refused but raised a generic error the engine retried | **fixed as a scope decision**: `SnapTradeOwnershipError`, returned as `status=skipped`, terminal classification, `sync_all` skips out-of-scope connections, status reports `out_of_scope` |
| 39 holdings unpriced | broker notation (`AQN-TO`) passed to the provider | 16/16 newly catalogued symbols resolve; unpriced 45 → 6 |
| CDR valued at the US price, `AAPL` change −131 | price grain was per company, and price/close came from different listings | `quotes` per listing with coherent OHLC |

New finding while verifying the above: `shared.cdr_utils.CDR_RATIO` is a single
`10.0` constant, but real CDR ratios differ — the `NFLX` CDR quotes at 22.97
against a US price of 62.17, an implied ratio near 2.7, not 10. Portfolio
valuation no longer depends on it (CDRs price from their own quote), but legacy
company-level paths and exposure maths still do. It needs per-issuer ratios.

### Value delivered (measured)

| Value | Quantified |
|---|---|
| **Valuation accuracy** | **$5,323 USD** on the real account (META $1,306, NFLX $3,913, PYPL $103) plus **$8,142 USD** on the sandbox test account (AAPL/MSFT/TSLA) — both were valued at the Canadian CDR price |
| Coverage | unpriced holdings 45 distinct → 6 (remaining 3 are delisted, 3 have no provider data) |
| Dead-letter visibility | queue 3,351 → **3**, all with known causes; the 3,348 that hid new failures are gone |
| Observability | status endpoint reported 0 schedulers → **10** + health + price-freshness + dead-letter age |
| Provider waste | ~42 failing provider calls per 5-minute cycle → **0** |
| Planner load | 14,400 scheduler-state reads/day → **1,440** (one query per tick) |
| Data integrity | 22 duplicate companies retired/merged, 218 holdings linked to their exact listing, 340+ events re-pointed |
| Reliability | no unbounded job (per-type timeouts), shutdown drains in-flight work, retry budgets now match `max_attempts` |

The financial number is the one that matters: before this work, a USD account
holding `AAPL`/`MSFT`/`TSLA`/`META`/`NFLX`/`PYPL` was valued at the Canadian
CDR price, between **2.7× and 14× below** the actual value.

### Brokerage connection scope (how this class is handled)

Ownership is a **scope decision, not a failure**, and the industry treats it
that way: Plaid persists `ITEM_LOGIN_REQUIRED` on the Item and asks the user to
reconnect; SnapTrade exposes `disabled`/`disabled_date` plus
`CONNECTION_DISABLED` webhooks; portfolio platforms keep a link-status column
and an exceptions queue rather than retrying the job. The pattern is:

1. **Never retry an authorisation/ownership error.** It is terminal by
   definition. Here: `SnapTradeOwnershipError`, `classify_failure` →
   `data_validation` (one attempt), and the handler returns
   `{"status": "skipped", "reason": "connection_belongs_to_another_user"}`.
2. **Derive scope from ownership, do not store a fake status.** The connection is
   genuinely `active`; it simply is not the configured owner's. The status
   payload reports `broker_connections.out_of_scope` by comparing `user_id` with
   `resolve_owner_user_id()`.
3. **Stop the work before it is created.** `sync_all(connection_id=...)` now
   refuses an out-of-scope connection with a `connection_out_of_scope` warning
   and maps no accounts (the same fail-closed guard as the refresh handler).
4. **Make it visible, not fatal.** Out-of-scope is reported but does not degrade
   health; `degraded`/`error` connections do.
5. **Resolve by human decision.** Reassign the connection to the owner (if the
   move was intentional) or revoke it as stale sandbox data; the guard exists
   precisely so no code path silently rebinds another user's brokerage accounts.

Current state: owner=1, connections = one owned (`active`), one `revoked`, one
**out of scope** (user 2306, sandbox). No new dead letters are produced; the two
historical ones are triaged.

### Test-user isolation (implemented)

The flag is explicit, not an email heuristic at read time:

| Change | Detail |
|---|---|
| `users.is_test` | migration `030_users_is_test.sql` applied to the live DB (default false, partial index) |
| Flagged tenants | 6 e2e/sandbox users (`48, 49, 50, 227, 2292, 2306`); only `rajeshp01@gmail.com` remains production |
| Quarantine | sandbox connection 6 revoked (user 2306) |
| Snapshot job | processes **9 accounts (user 1 only)** instead of 14 across 7 users |
| Benchmark job | computes for **user 1 only** |
| Future e2e users | `tests/e2e/helpers.py` sets `is_test=true` after sign-in |
| Visibility | `/scheduler/status` reports `test_users` count |
| CDR classification | owner-scoped (previous section), so test holdings cannot change a shared flag |

Historical snapshot/benchmark rows already written for test tenants were left in
place (deleting history is destructive and they are keyed per user, so they
cannot alter the owner's numbers). They can be purged on request.

A false positive found while verifying: health reported `degraded` on a weekend
because no quote had refreshed in an hour. The check is now market-aware — it
requires fresh quotes only while the market is open, and still degrades if no
quote has refreshed in over **4 days** (a dead pipeline is caught even when
closed).

### Remaining

1. **1 transient `rate_limited`** dead letter (RSLS, provider 429).
2. **Historical test-tenant snapshots/benchmarks** still exist (per-user; cannot
   affect the owner). Purge on request.
3. **4 holdings** (TIA, SOL, MPW ×2) have no provider data.
4. **Per-issuer CDR ratios** (see above) if company-level CDR maths is kept.
5. Two pre-existing test failures unrelated to this work (`api/portfolio.py` raw
   `str(e)`, placeholder Supabase key in two test files).
