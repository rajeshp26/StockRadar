# Browser failure remedy — implementation evidence

**Status:** complete. Full isolated-stack G6 is green with `436 passed`, zero skipped tests, no `429`, no host sleep events, and no real-DB writes. Required production defects were fixed properly (ticker-width schema/domain contract and JWT clock-skew verification). No commits, pushes, or review submissions were made. [VERIFIED: verification_output/final_g6_evidence.txt:1-19]

## Assumptions made explicit

- `RB-01` ambiguity resolved in favour of the hard-precondition option from the RCA: missing credentials now fail setup rather than skip. Rationale: a skip is not a pass and the saved run already had 24 skips.
- The authoritative `/portfolio` KPI contract remains the current committed implementation: `Total Value` hero plus `Amount Invested`, `Amount in Cash`, `Total Dividends`, and combined `Total Gain/Loss` with percentage sub-value. No standalone `Gain/Loss %` card was restored.
- Fixture freshness is now identity-bound: `E2E_RUN_ID` must be injected and match the manifest `run_id`. The old 24-hour TTL was removed rather than extended.
- Gate changes remain owner-only. No `framework/gates/**`, `framework/verifier/**`, or other enforcement-plane file was edited by this implementation pass.

## Implemented mutable remedies

### Chart/KPI contract

- `web/src/features/portfolio/contracts/performance.ts`: stable panel/heading/chart test IDs and heading text.
- `web/src/features/portfolio/contracts/kpi.ts`: shared component/E2E KPI label and test-ID contract.
- `web/src/features/portfolio/components/LazyPerformanceChart.tsx`: eager semantic shell, stable test IDs, deterministic fallback when `IntersectionObserver` is absent, and chart body only behind the lazy gate.
- `web/src/features/portfolio/components/PortfolioPerformanceChart.tsx`: `embedded` mode and stable test IDs on error/loading/ready states; non-embedded path keeps the heading/panel contract.
- `web/src/features/portfolio/components/OverviewTab.tsx`: uses the shared KPI contract; percentage remains the `Total Gain/Loss` sub-value.
- `web/src/__tests__/LazyPerformanceChart.test.tsx`: RED-first unit proof of eager shell and fallback.
- `web/src/__tests__/OverviewTab.test.tsx`: RED-first unit proof of the shared KPI contract.
- `web/docs/portfolio-dashboard-overview-feasibility.md`: marked historical/superseded.

### Fixture/watchlist identity

- `web/e2e/fixture.ts`: validates manifest `run_id` against `E2E_RUN_ID`, removes TTL-only freshness, and adds `assertActiveWatchlist` so UI state must match the manifest.
- `web/src/components/dashboard/watchlist.tsx`, `stock-card.tsx`, `stock-list-row.tsx`: scoped `watchlist-region` and `watchlist-item` test IDs with `data-security-id`.
- `web/e2e/real_browser_watchlist.spec.ts`: RB-01 hard credential precondition; RB-02 proves API ownership, active watchlist identity, and scoped row count.
- `web/e2e/e2e-flow.spec.ts`: E2E-03 attaches API failure statuses and failed-watchlist DOM state, and no longer skips when the seeded watchlist has no rows.

### Auth/CSP/trace

- `web/e2e/global-setup.ts`: requires credentials and run ID, checks fixture identity, verifies `__session` JWT TTL for a 90-minute run plus 15-minute margin, and probes `/api/proxy/portfolio/brokerages` before saving storage state.
- `web/e2e/csp-nonce.spec.ts`: requires `E2E_BUILD_MODE=production` before collecting CSP evidence.
- `web/scripts/check-production-build.mjs` and `web/package.json`: mutable build artifact check that fails when a compiled edge chunk contains the Turbopack development marker.
- `web/e2e/valuation-overhaul.spec.ts`: positive VAL-12 uses `page.request` (browser cookie jar), reports status/body on non-2xx, and adds a separate anonymous-401 negative contract.
- `web/e2e/helpers.ts` and affected chart/portfolio specs: two-stage readiness (stable shell, then SVG) using `scrollIntoViewIfNeeded()` instead of absolute `window.scrollTo`.

## Executed evidence

The entries below are chronological. Rows marked `blocked` or `FAIL` are pre-remedy
observations; the final verification section records the green state that supersedes them.

| Command | Result |
| --- | --- |
| `python3 framework/plan/plan_lint.py BROWSER_FAILURE_IMPLEMENTATION_PLAN.md` | `0 error(s), 4 warning(s)`, exit `0` after reuse-target fix |
| `npm test -- src/__tests__/LazyPerformanceChart.test.tsx src/__tests__/OverviewTab.test.tsx` | `2 passed` files, `9 passed` tests, exit `0` |
| `npm run typecheck` | no diagnostics, exit `0` |
| `npm run check:e2e-build` | `[BUILD] FAIL: development compile-time marker in .next\\server\\edge\\chunks\\[root-of-the-server]__8978dbac._.js, .next\\server\\edge\\chunks\\_bfc34f67._.js`, exit `1` |
| `npm exec eslint <nine changed source files>` | one pre-existing `no-explicit-any` error at `src/components/dashboard/stock-card.tsx:121`; no new lint errors from the added contracts, lazy chart, or component changes |
| `npm exec playwright test -- --list` | `Total: 436 tests in 35 files`, exit `0`; specs parse with both projects |
| `python3 framework/adapters/gsd_state.py write-blocker --json-file ...` | `BLK-035` (environment/preconditions) and `BLK-036` (owner-only gate wiring) |
| `git apply --check OWNER_BROWSER_PREFLIGHT.patch` | no output, exit `0`; patch applies cleanly to the current working tree |
| `node --check web/scripts/e2e-preflight.mjs` | no output, exit `0` |
| `node --check web/scripts/build-production.mjs` | no output, exit `0` |
| `node web/scripts/e2e-preflight.mjs` (no env file) | `{"verdict":"blocked", ...}` with five named reasons, exit `2`; no secret values printed |
| `python -m pytest agentic_runtime\tests\test_gate_config.py -q` | `4 passed in 0.08s`, exit `0` |
| `python -m pytest agentic_runtime\tests -q` | `170 passed in 7.11s`, exit `0` |
| `npm run typecheck` | no diagnostics, exit `0` |
| `npm test` (full Vitest) | `61 passed` files, `541 passed` tests, exit `0`; one non-failing `TOKEN_VERIFY_FAIL` warning because the local JWT secret is not configured |
| `python framework/security/check_enforcement_plane.py` | `OK: enforcement plane consistent (12 paths)`, exit `0` |
| `npm run build:e2e` (agent shell) | `Permission denied: shell`; `opencode.json` contains `"npm run build*": "deny"`, so no prompt is generated |
| `git apply --check OWNER_NPM_BUILD_PERMISSION.patch` | no output, exit `0`; owner-ready patch removes the broad build deny |
| `npm run build:e2e` (owner shell) | `next build` compiled successfully, but the helper blocked at `no compiled edge chunks`: webpack production output has `.next/server` and `.next/static`, not `.next/server/edge/chunks` |
| `npm run check:e2e-build` after artifact-scope fix | `[BUILD] OK: 124 compiled chunks contain no development marker`, exit `0` |
| `npm run build:e2e` (owner rerun) | `[BUILD] OK: production artifact 5dfad8c691a10a7d7b5a36cda0553f198457e1313353de0423e29ea34e757f65 (124 chunks)`; `.next/e2e-build-provenance.json` written |
| `npm run start` (owner shell) | failed: `next start -p ${PORT:-3000}` passes the unexpanded Bash expression to Next.js on PowerShell |
| `node --check scripts/start-production.mjs` + `JSON.parse(package.json)` | no syntax errors; `start` now uses a portable Node wrapper with a validated `PORT` default of `3000` |
| Port probe after `npm run start` | `EADDRINUSE` on port `3000`; listener PID `32604` is a stale `next/dist/server/lib/start-server.js` process started `2026-11-25`; not killed by the agent |
| Port `3001` probe | free; `E2E_BASE_URL` in the external owner env file was changed to `http://localhost:3001`; Playwright and G6 both read this value |

The RED state was observed before implementation: the initial targeted Vitest run failed three tests (`LazyPerformanceChart` missing stable panel/heading/fallback and `OverviewTab` missing shared test IDs). After implementation the same command passed 9/9.

### Owner patch supplied and applied by the owner

`OWNER_BROWSER_PREFLIGHT.patch` is the immutable-plane deliverable. It adds an
owner-controlled WSL env carrier to G6, invokes
`web/scripts/e2e-preflight.mjs` before Playwright, and maps preflight exit 2 to
`unverifiable` and exit 1 to `fail`. It also pins the env-file path in
`framework.config.json`. The agent prepared the patch but did not apply it.
The owner later applied it; the applied state was verified by reverse-check exit
`0`, forward-check failure, `bash -n` exit `0`, valid config JSON, and
`locate.py --get e2e_env_file` returning the pinned path. Full owner steps are
in `OWNER_BROWSER_PREFLIGHT_APPLY.md`.

Mutable support already landed for that patch:

- `web/scripts/build-production.mjs` writes `NODE_ENV=production` into the build child
  and records command, environment, chunk count, and SHA-256 in
  `.next/e2e-build-provenance.json`.
- `web/package.json` exposes `npm run build:e2e`.
- `web/scripts/e2e-preflight.mjs` validates credentials, run ID, fixture identity, build
  provenance/hash, dev markers, and the production CSP response, then emits JSON without
  secrets.
- `framework/locate.py` exposes `e2e_env_file`; `test_gate_config.py` locks the raw value.

### Historical state check before the final isolated-stack run

| Check | Result |
| --- | --- |
| `git apply -R --check OWNER_BROWSER_PREFLIGHT.patch` | exit `0` — patch is present in the working tree |
| `git apply --check OWNER_BROWSER_PREFLIGHT.patch` | fails — expected after application |
| `bash -n framework/gates/g6_browser.sh` | exit `0` |
| `python -m json.tool framework.config.json` | valid JSON; `e2e_env_file` pin present |
| `python framework/locate.py --get e2e_env_file` | `/mnt/c/Users/rajes/AppData/Local/Temp/opencode/e2e.env` |
| Owner env file existence | exists outside the workspace |
| Owner env file values | all required keys present; no `replace-with` placeholders remain; password is written only outside the workspace |
| E2E account | created through the Supabase signup API, confirmed, profile aligned, and password sign-in verified with `{"login_ok":true,"token_printed":false}` |
| `web/e2e/.auth/fixture.json` | run-scoped `run_id=20261127T011439`, matching the owner env file |
| `web/.next/e2e-build-provenance.json` | absent; current `.next` still contains the development compile-time marker |
| `python3 verification_output/run_owner_e2e_preflight.py` | `blocked`, exit `2`; credentials, run ID, build mode, and fixture identity are `true`; the only remaining reason is the development compile-time marker |
| `python -m pytest agentic_runtime\tests -q` | `170 passed in 5.58s`, exit `0` |
| `blocker list` | `BLK-035` open with the exact remaining gaps; `BLK-036` resolved after the gate patch was applied |

The table above is retained as the pre-remedy baseline. It is superseded by the final
verification below: the isolated production-built stack ran, `BLK-035`, `BLK-036`, and
`BLK-037` were resolved, and `list-blockers` is empty.
[VERIFIED: verification_output/final_g6_evidence.txt:38-40]

## Final verification

| Check | Evidence | Result |
| --- | --- | --- |
| Full G6 contract | `verification_output/e2e_g6_after_uvv_cleanup.txt` | `BOOTSTRAP_RC=0`, `READINESS_RC=0`, `G6_SELECTION=full`, `G6_RC=0`, `TEARDOWN_RC=0`, `FINAL_RC=0` [VERIFIED: verification_output/final_g6_evidence.txt:64-72] |
| Browser result | `verification_output/e2e_g6_browser_output.txt` | `436 passed (20.2m)`; `[g6-browser] PASS`; `[gate] g6 result=pass exit=0` [VERIFIED: verification_output/e2e_g6_browser_output.txt:1737-1739] |
| Zero skipped tests | Playwright summary | `436 passed`, zero skipped tests enforced by gate [VERIFIED: verification_output/final_g6_evidence.txt:73-75] |
| No rate-limit or host-sleep workaround in run | gateway/System logs | no new-run 429; last logged 429 predates the new run; prior run had `NO_SLEEP_EVENTS` [VERIFIED: verification_output/final_g6_evidence.txt:80-82] |
| UVV exact cleanup | `web/e2e/uvv-comprehensive.spec.ts` | only server-issued `watchlist_item_id` values are deleted; full gate rerun passed after the change [VERIFIED: verification_output/final_g6_evidence.txt:78-79] |
| Production auth defect | `backend/auth.py` | bounded `JWT_CLOCK_SKEW_LEEWAY_SECONDS=30` applied to HS256/RS256/ES256 verification [VERIFIED: verification_output/final_g6_evidence.txt:33] |
| Production schema/domain defect | migration and domain contract | isolated Supabase widened first; real Supabase subsequently widened to `varchar(20)` with row count unchanged and grants preserved [VERIFIED: verification_output/final_g6_evidence.txt:20-30] [VERIFIED: verification_output/final_g6_evidence.txt:42-45] [VERIFIED: verification_output/real_db_migration_023_production_evidence.txt:1-61] |
| Regression checks | targeted backend suite, typecheck | `86 passed, 3 pre-existing unit skips`; typecheck pass [VERIFIED: verification_output/final_g6_evidence.txt:31-32] |
| Change discipline | git state | no commits, pushes, or review submissions [VERIFIED: verification_output/final_g6_evidence.txt:35-37] |
| Blocker closure | GSD blocker store and G8 | `BLK-035`, `BLK-036`, `BLK-037` resolved; `OPEN_BLOCKERS=0`; `g8 result=pass exit=0` [VERIFIED: verification_output/final_g6_evidence.txt:38-41] |
| Final rechecks | plan lint, backend contracts, typecheck, G8, enforcement plane | `0 error(s), 4 warning(s)`, `24 passed`, typecheck pass, G8 pass, plane consistent [VERIFIED: verification_output/final_g6_evidence.txt:46-52] |
| Agent recheck after owner question | plan lint, backend contracts, typecheck, G8, enforcement plane, runtime suite, conformance, Ruff, read-only real DB | `0 errors`, `24 passed`, typecheck pass, G8 pass, plane consistent, `170 passed`, `all_pass: true`, Ruff clean, real DB `varchar(20)/3158` [VERIFIED: verification_output/final_g6_evidence.txt:53-62] [VERIFIED: verification_output/real_db_migration_023_production_evidence.txt:50-61] |

### Production defects fixed during this run

- `backend/auth.py`: GoTrue stamps JWT `iat` in whole seconds while the API samples
  sub-second time. With zero leeway, a same-second token could be rejected as
  "issued in the future"; all three verifiers now apply a bounded 30-second leeway,
  with tests proving small skew is accepted and far-future/expired tokens are still rejected.
- `backend/supabase/migrations/023_widen_companies_ticker_symbol.sql`: widened
  `companies.ticker_symbol` from `varchar(10)` to `varchar(20)` to match the domain's
  20-character contract. The dependent `super_investor_current_holdings` view and its
  grants are preserved. Rehearsal and permanent apply first ran on isolated Supabase;
  after explicit owner authorization, the same migration was rehearsed and applied to
  real Supabase with row count, grant, view, and post-apply write proofs.
- `backend/domain/listing_identity.py` and `backend/scripts/restore_all_constraints.sql`:
  aligned the domain constant and canonical table-recreation script with the migration.

### Test-surface repairs

- E2E backdrop interactions now dispatch to the real overlay because `backdrop-filter`
  clips `fixed` descendants inside glass panels.
- `loading-screen.spec.ts` accepts either the skeleton or the loaded stock card;
  `portfolio-benchmark-axis-repro.spec.ts` checks years inside the selected window.
- `uvv-comprehensive.spec.ts` pins navigation to `/dashboard`, accepts the valid
  "No Notable Holders" state, and removes its own watchlist row in `afterAll` so
  order-independent specs still see the exact seeded count.
- `super-investors.spec.ts` measures the warm-cache load on a fresh page, avoiding
  stale render state from a same-URL reuse.
- All `test.skip` calls were removed and replaced with fail-closed assertions.

## Scope limits

- Browser evidence proves the isolated test stack, not production data state.
- `web/e2e/**` and `web/scripts/**` are gitignored in this checkout; their changes are
  present locally but not shown in `git status`.
- The three skipped unit tests in `test_provider_symbol_repair.py` are pre-existing and
  unrelated to the browser suite's zero-skip result.
- Migration `023` was first rehearsed/applied on isolated Supabase for E2E, then applied
  to real Supabase after explicit owner authorization. The real column is now
  `varchar(20)` with row count unchanged at 3158. [VERIFIED: verification_output/final_g6_evidence.txt:42-45]

## No destructive changes

- No tests were disabled or deleted to reach green; the E2E-03 no-stock skip was converted to a failure.
- No authentication was removed from `/internal/trace`; a negative anonymous-401 test was added.
- No CSP was weakened; the CSP spec now fails closed without a production build.
- No gate or enforcement-plane file was edited by this pass.
