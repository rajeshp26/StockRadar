# Browser gate failure — evidence-only review, existing design, and production-grade remedies

**Review mode:** evidence audit. No inferred intent, no external acronym expansion, and no conclusion beyond what the cited artifact supports. Items that cannot be proven from the available evidence are marked `NOT ESTABLISHED`.

**Change scope:** the evidence analysis below was produced first; the mutable-plane remedies were then implemented in the working tree and recorded in `BROWSER_FAILURE_IMPLEMENTATION_EVIDENCE.md`. The immutable G6/config wiring is supplied as `OWNER_BROWSER_PREFLIGHT.patch` and was not applied by the agent. All work remains uncommitted.

**Run under review:** `framework/telemetry/browser/runs/20261126T150826Z` — `42 failed`, `24 skipped`, `368 passed (38.3m)`; the G6 gate recorded `[gate] g6 result=unverifiable exit=3` with `{"skipped":24}`: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:1950-1994], [VERIFIED: OWNER_APPLY_VERIFICATION.md:67-78].

**Terminology:** no tracked repository file expands “AMP” as an acronym. `git grep -n -i -E '\bamp\b'` matched only unrelated `.lifecycle` audio-fixture text (`amp/DSP variant`, `amp variant B`) and HTML-entity/escaping text (`&amp;`). `git grep -n -i -E 'Agentic Model Platform|agentic model platform|amp stands for|AMP acronym'` exited `1` with no output; `git log --all --oneline -S "Agentic Model Platform" -i` also produced no output. A repo-wide `*.md` search found only this analysis file, `.lifecycle` audio fixtures, and `&amp;` escaping docs; the `*.patch` search found none. The repository’s own names are “Agentic Lifecycle Framework” [VERIFIED: README.md:8] and “Agentic runtime (six-plane controls)” [VERIFIED: .github/workflows/ci.yml:95-96]. In the context of this review, the evidence-supported working meaning is the six-plane agentic framework/runtime evaluated here [VERIFIED: .planning/AGENTIC_FRAMEWORK_PRODUCTION_DESIGN.md:29-38]. This resolves the working term from context; it is not a documented expansion of the initials.

---

## 1. Executive summary

All 42 failed tests are mapped to six observed failure surfaces. The mapping is an accounting of observed errors, not a claim that every upstream cause is proven.

| Observed failure surface | Failure numbers | Count | What is CONFIRMED | What is NOT ESTABLISHED |
| --- | --- | ---: | --- | --- |
| Auth/session state | #2, #3, #4, #5, #9, #11, #12, #20, #21, #22, #23, #38, #40, #41 | 14 | 12 failures directly show `401` or missing credentials; #3/#21 show `Failed to load watchlist` in the DOM | That #3/#21 received the same 401 as the other auth-group tests; that fresh credentials would make all 14 pass |
| Performance chart not present in mobile overview | #14–#18, #24–#26, #29, #31–#37 | 16 | 15 tests time out waiting for the exact text `Portfolio Performance`; #29 times out waiting for a chart render predicate; the lazy wrapper renders no heading before intersection | Why `IntersectionObserver` did not fire; whether benchmark/axis logic is correct |
| Portfolio summary-card contract mismatch | #6, #7, #8, #27, #28, #30 | 6 | The ignored/generated E2E spec expects a stale separated-card contract; current committed `/portfolio` source uses a hero `Total Value` plus combined `Total Gain/Loss` with percentage sub-value | Whether product later wants the separated card restored; that is a new UI change, not required to repair these failures |
| Watchlist row-count mismatch | #10, #39 | 2 | Manifest says 5; page rendered 50 | Whether 50 came from mutated watchlist data or an over-broad selector |
| Development CSP observed at E2E base URL | #1, #19 | 2 | Response had dev CSP; compiled edge chunk has the development compile-time value | Which server process/command served port 3000 during the saved run; why that artifact was selected |
| `/internal/trace` call without browser cookies | #13, #42 | 2 | Endpoint requires auth; test uses top-level `request`, which Playwright documents as isolated; assertion fails at `resp.ok()` | The exact HTTP status returned in the saved run; trace data assertions never ran |

The 24 skips are classified from the run’s list reporter:

- 12 `uvv-comprehensive` tests: 6 per project: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:560-565], [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:807-812].
- 6 `e2e-flow` tests: E2E-01, E2E-02, E2E-09 per project: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:347-355], [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:672-680].
- 4 `login` tests: LOGIN-08 and LOGIN-09 per project: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:369-370], [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:694-695].
- 2 `_probe_dropdown` placeholder tests: one per project: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:5], [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:612].

Skips are not passes: [VERIFIED: framework/opencode/rules/evidence.md:27-31], [VERIFIED: framework/gates/g6_browser.sh:186-209].

**Patch causation:** the saved evidence does not attribute any failure to `OWNER_PRODUCTION_FIX.patch`. That patch’s file scope is G6, stack probe, configuration, and tests: [VERIFIED: OWNER_PRODUCTION_FIX.patch:1-4], [VERIFIED: OWNER_PRODUCTION_FIX.patch:57-60], [VERIFIED: OWNER_PRODUCTION_FIX.patch:256-259], [VERIFIED: OWNER_PRODUCTION_FIX.patch:270-274], [VERIFIED: OWNER_PRODUCTION_FIX.patch:349-353]. The failures observed here are in web/E2E behavior and environment state. This is a scope observation, not a universal causal proof.

---

## 2. Framework rules that apply to these failures

This section does not claim what every professional framework does. It states the rules in this repository and recommends remedies consistent with them.

1. **Evidence class must be named before running.** Visible behavior needs browser evidence; real-stack multi-component behavior needs a real-stack test; authorization denial needs an integration test: [VERIFIED: framework/opencode/rules/evidence.md:3-18].
2. **Unverifiable is not pass.** Missing credentials, absent drivers, unproven build provenance, and stale fixtures must not become silent passes: [VERIFIED: framework/opencode/rules/evidence.md:27-31], [VERIFIED: framework/opencode/rules/evidence.md:38-50].
3. **A claim without this-run evidence is not done.** Commands, exit codes, and artifacts are required: [VERIFIED: framework/opencode/rules/definition-of-done.md:3-9].
4. **Uncertainty must be explicit.** Do not pick between competing interpretations silently; present options and stop for clarification where a decision is required: [VERIFIED: framework/opencode/rules/definition-of-done.md:11-12].
5. **A non-complete stop needs a visible blocker record** with a named missing item and what was tried: [VERIFIED: framework/opencode/rules/blockers.md:3-17].
6. **The gate judges; agents do not edit the gate.** G6 documents `0 pass`, `1 fail`, `3 unverifiable`; it judges failure before skip extraction and probes stack liveness at close: [VERIFIED: framework/gates/g6_browser.sh:10-11], [VERIFIED: framework/gates/g6_browser.sh:176-209], [VERIFIED: framework/gates/g6_browser.sh:211-231].
7. **Enforcement plane is agent-immutable.** `framework/gates/**` is inside the immutable fence: [VERIFIED: AGENTS.md:55-80].

Recommended workflow: add a failing contract/preflight check, implement the fix, run the targeted specs, then run the full gate. Gate changes require an owner-applied patch.

---

## 3. Auth/session state — 14 failures

### 3.1 Evidence

- `E2E_TEST_EMAIL` and `E2E_TEST_PASSWORD` are commented out in `web/.env.e2e`; the file itself states login-dependent tests skip when they are absent: [VERIFIED: web/.env.e2e:7-14].
- The run log starts with `[E2E] E2E_TEST_EMAIL and E2E_TEST_PASSWORD not set`: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:1].
- `globalSetup` warns and returns when credentials are absent; when present, it logs in and saves storage state: [VERIFIED: web/e2e/global-setup.ts:12-23], [VERIFIED: web/e2e/global-setup.ts:25-77].
- The stored `__session` cookie has `exp=1795665705` embedded in its JWT value, corresponding to `2026-11-26T04:01:45Z`; the saved run ID is `20261126T150826Z`: [VERIFIED: web/e2e/.auth/user.json:13-21].
- Direct failures include:
  - `brokerages status 401`: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:884-886].
  - `HTTP 401 {"detail":"Invalid or expired token"}` for both fixture watchlists: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:936-938], [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:958-960].
  - `401` where `200` was expected and `401` where `404` was expected in valuation API checks: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:1113-1116], [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:1135-1138].
  - `RB-01` throws `real-browser login requires injected E2E credentials`: [VERIFIED: web/e2e/real_browser_watchlist.spec.ts:42-45], [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:1060-1062].
- `E2E-03` fails at line 104 while re-entering `/dashboard`; its error context shows `heading "Failed to load watchlist"` and `Something went wrong. Please try again.`: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:921-928], [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/artifacts/e2e-flow-E2E-Flow-—-Dashbo-86262--watchlist-to-analysis-page-chromium/error-context.md:40-49].

### 3.2 Existing design, strictly from source

There are two auth mechanisms:

1. Login-dependent tests skip when credentials are absent; that behavior is documented in `.env.e2e` and implemented in `globalSetup`.
2. Storage-state tests load `web/e2e/.auth/user.json`. `globalSetup` writes that file only when credentials are supplied. Nothing in the cited setup validates token TTL after writing it: [VERIFIED: web/e2e/global-setup.ts:68-77].

### 3.3 Root cause status

- **CONFIRMED:** the run lacked injected credentials, and the stored `__session` token carried an expiry before the run timestamp. Twelve failures directly show `401` or a missing-credentials throw.
- **CONFIRMED:** `E2E-03`/`E2E-03 mobile` reached a failed-watchlist UI state.
- **NOT ESTABLISHED:** that the `E2E-03` failures received the same `401` body as the fixture/valuation tests; its own failure block records only a missing anchor and the DOM error state.
- **NOT ESTABLISHED:** that fresh credentials would make all 14 tests pass; no fresh authenticated run was performed.

### 3.4 Production-grade remedy

1. Add a gate preflight that stops before Playwright starts when:
   - credentials are absent and the suite requires them;
   - the storage-state JWT `exp` is not beyond `now + expected_run_duration + margin`;
   - a protected endpoint does not return the expected status using the exact storage state the suite will load.
2. Generate storage state per run from secrets; do not treat a checked-in `user.json` as authoritative.
3. After login in `globalSetup`, verify a protected endpoint before saving state.
4. Make `RB-01` consistent with either policy:
   - skip when credentials are absent, or
   - make credentials a hard gate precondition so the suite never starts without them.
5. For `E2E-03`, attach the failing API response status/body when the dashboard enters the `Failed to load watchlist` state. Without that, its specific upstream cause remains unclassified.
6. Keep a separate negative contract test for expired/invalid tokens returning `401`; do not conflate that expected negative result with a positive login-flow requirement.

---

## 4. Performance chart not present in mobile overview — 16 failures

### 4.1 Evidence

- `LazyPerformanceChart` starts with `inView = false` and mounts `PortfolioPerformanceChart` only after `IntersectionObserver` reports intersection: [VERIFIED: web/src/features/portfolio/components/LazyPerformanceChart.tsx:6-31].
- Before intersection, it renders a skeleton `div` with no heading: [VERIFIED: web/src/features/portfolio/components/LazyPerformanceChart.tsx:28-36].
- The exact text `Portfolio Performance` is rendered inside `PortfolioPerformanceChart`, not in the lazy wrapper: [VERIFIED: web/src/features/portfolio/components/PortfolioPerformanceChart.tsx:99-105].
- The failing mobile tests wait for that exact text after `window.scrollTo`, for example: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:1174-1195].
- `PD-E2E-15` uses a chart-render predicate instead of the heading and still times out: [VERIFIED: web/e2e/portfolio-overview.spec.ts:227-244], [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:1581-1596].
- Run probes recorded `hasHeading:false` and `hasChartPanel:false` while the wrapper was present: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:635-636].

### 4.2 Existing design, strictly from source

The `/portfolio` route renders `PortfolioTabShell`; the overview tab renders `OverviewTab`; `OverviewTab` renders `LazyPerformanceChart`: [VERIFIED: web/src/app/(authenticated)/portfolio/page.tsx:29-33], [VERIFIED: web/src/features/portfolio/components/PortfolioTabShell.tsx:37-49], [VERIFIED: web/src/features/portfolio/components/OverviewTab.tsx:163-168].

A separate legacy component, `PortfolioOverview.tsx`, mounts `PortfolioPerformanceChart` eagerly: [VERIFIED: web/src/features/portfolio/components/PortfolioOverview.tsx:85-86]. The source therefore contains two different mount paths for the same chart.

### 4.3 Root cause status

- **CONFIRMED:** 15 tests fail before reaching their substantive chart assertions because the heading is inside the not-yet-mounted lazy child. The 16th, `PD-E2E-15`, fails its chart-render predicate.
- **CONFIRMED:** benchmark and axis assertions in those specs were not evaluated in this run.
- **NOT ESTABLISHED:** why the observer did not fire despite scripted scrolling. Candidate mechanisms are not proof.

### 4.4 Production-grade remedy

1. Keep a stable semantic shell in the DOM before intersection: heading, panel role, and a stable `data-testid`. Put only the expensive Recharts body behind the lazy gate.
2. Provide a deterministic fallback when `IntersectionObserver` is unavailable.
3. If the overview sits inside a scroll container, observe that container; otherwise use `scrollIntoViewIfNeeded()` in specs rather than absolute `window.scrollTo`.
4. Split test readiness into two waits: stable panel first, chart SVG second. This distinguishes “panel missing” from “chart data missing”.
5. Add a component test for the eager semantic shell and a browser test for post-intersection chart rendering.
6. Unify or explicitly align the two portfolio mount paths so they expose the same heading/test ID contract.

---

## 5. Portfolio summary-card contract mismatch — 6 failures

### 5.1 Evidence

- `PD-E2E-09` expects `Total Value`, `Total Gain/Loss`, `Gain/Loss %`, and `Total Dividends`: [VERIFIED: web/e2e/portfolio-overview.spec.ts:149-160].
- Current `OverviewTab` cards are `Amount Invested`, `Amount in Cash`, `Total Dividends`, and `Total Gain/Loss`; the percentage is a sub-value of `Total Gain/Loss`: [VERIFIED: web/src/features/portfolio/components/OverviewTab.tsx:102-142].
- `getSummaryCardValue` looks for `p.text-xl`: [VERIFIED: web/e2e/helpers.ts:60-63]. The current `Total Value` hero card uses `p.text-3xl`: [VERIFIED: web/src/features/portfolio/components/OverviewTab.tsx:145-160].
- `PD-E2E-17` seeks the nearest `div` ancestor containing `grid` from the `Total Value` card: [VERIFIED: web/e2e/portfolio-overview.spec.ts:262-274]. In current source, `Total Value` is outside the KPI grid; the grid starts after that card: [VERIFIED: web/src/features/portfolio/components/OverviewTab.tsx:145-165].
- The failures are `Gain/Loss %` not found and 120s timeouts on `textContent`/`getAttribute`: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:980-1001], [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:1009-1028], [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:1036-1052].
- Git history resolves the contract direction: `git log -p -S "Gain/Loss %" -- web/src/features/portfolio/components/OverviewTab.tsx` shows commit `00f96bc1` (2026-10-06) explicitly replacing the four separated cards (`Total Value`, `Total Gain/Loss`, `Gain/Loss %`, `Total Dividends`) with the current hero `Total Value` plus `Amount Invested`, `Amount in Cash`, `Total Dividends`, and combined `Total Gain/Loss` cards.
- `web/e2e/` is gitignored [VERIFIED: .gitignore:63-66]; `git check-ignore -v web/e2e/portfolio-overview.spec.ts` returned `.gitignore:66:web/e2e/`, and `git ls-files --error-unmatch web/e2e/portfolio-overview.spec.ts` failed with “pathspec … did not match any file(s) known to git”. The failing spec is therefore a local artifact, not a committed contract.
- `web/docs/portfolio-dashboard-overview-feasibility.md` is a descriptive snapshot of the earlier 93-line component with the separated cards [VERIFIED: web/docs/portfolio-dashboard-overview-feasibility.md:3-7]. Its proposed work is account filtering and account breakdown, not restoring a separated KPI card.
- `backend/docs/PORTFOLIO_IMPROVEMENTS.md` describes the redesigned Overview tab with `NET WORTH`, `TOTAL GAIN / LOSS`, `YTD DIVIDENDS`, and `HOLDINGS`; the percentage is shown as a subtitle under gain/loss, not as a separate card [VERIFIED: backend/docs/PORTFOLIO_IMPROVEMENTS.md:126-132].
- `backend/docs/STOCK_PERFORMANCE_DESIGN.md:2457-2466` combines gain/loss dollar and percentage into one headline, but it is explicitly scoped to `web/src/features/analysis/components/stock-performance-panel.tsx`, not `/portfolio`. It corroborates the presentation pattern but does not define the portfolio route.

### 5.2 Root cause status

- **CONFIRMED:** the six failures are selector/contract mismatches against the current source.
- **RESOLVED FOR THIS REPAIR:** the authoritative `/portfolio` contract is the current committed implementation: a standalone `Total Value` hero card plus four KPI cards, with gain percentage rendered as the `Total Gain/Loss` sub-value [VERIFIED: web/src/features/portfolio/components/OverviewTab.tsx:102-165]. The route renders `PortfolioTabShell`, whose overview tab renders this component [VERIFIED: web/src/app/(authenticated)/portfolio/page.tsx:29-33].
- **CONFIRMED:** the separated-card expectation comes from a gitignored E2E artifact and an older descriptive document; neither overrides the current committed route implementation.
- **NOT ESTABLISHED:** that product now wants a new UI change restoring a standalone `Gain/Loss (%)` card. That would be a new requirement, not the defect behind these six failures.

### 5.3 Production-grade remedy

1. Update the E2E specs to the current contract: assert the `Total Value` hero, `Amount Invested`, `Amount in Cash`, `Total Dividends`, and `Total Gain/Loss` with its percentage sub-value.
2. Replace `.glass-panel.rounded-lg`, `.text-xl`, and XPath ancestor selectors with stable `data-testid` or role-based locators.
3. Add one shared KPI contract fixture used by component tests and E2E tests so a future UI change updates both deliberately.
4. Mark the feasibility document as historical/superseded where it says the component is 93 lines with four separated cards, or update its “Current State” section.
5. If product wants the separated card restored, accept that as a new product change with explicit owner approval and update component, docs, and E2E together; do not treat it as a browser-gate repair.

---

## 6. Watchlist row-count mismatch — 2 failures

### 6.1 Evidence

- The manifest declares default watchlist `item_count: 5`: [VERIFIED: web/e2e/.auth/fixture.json:5-10].
- `RB-02` compares page-wide `a[href*="/analysis/"]` to that count: [VERIFIED: web/e2e/real_browser_watchlist.spec.ts:80-86].
- The run expected 5 and received 50: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:1082-1092].
- The manifest was generated at `2026-11-26T00:10:31Z`; the runner ID is `20261126T150826Z`; `fixture.ts` accepts manifests up to 24 hours old: [VERIFIED: web/e2e/.auth/fixture.json:1-4], [VERIFIED: web/e2e/fixture.ts:33-34], [VERIFIED: web/e2e/fixture.ts:71-77].
- `readFixture()` validates version, age, shape, and minimum counts, but not that the current session still owns the exact seeded rows: [VERIFIED: web/e2e/fixture.ts:51-98].

### 6.2 Root cause status

- **CONFIRMED:** the expected value came from the manifest and the observed page count was 50, not 5.
- **NOT ESTABLISHED:** whether the extra 45 links came from mutations to watchlist 1, from links outside the intended watchlist container, or from both.

### 6.3 Production-grade remedy

1. Create a per-run watchlist with a unique `run_id` and exact seeded security IDs.
2. Bind the manifest to authenticated user/session identity and reject it when identity differs.
3. Assert seeded security IDs inside a scoped watchlist container, not a page-wide count.
4. Add teardown for the per-run watchlist.
5. Replace the 24-hour TTL with run identity/session binding.
6. Preflight the fixture before the suite starts and write a visible blocker when identity or freshness fails.

---

## 7. Development CSP observed at E2E base URL — 2 failures

### 7.1 Evidence

- The spec requires `'nonce-...'`, `'strict-dynamic'`, no `unsafe-inline` in `script-src`, and `cache-control: no-store`: [VERIFIED: web/e2e/csp-nonce.spec.ts:19-27].
- The response contained `script-src 'self' 'unsafe-inline' 'unsafe-eval'` and no nonce: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:861-863].
- `buildCsp(isDev, nonce)` emits that permissive string only in the `isDev` branch: [VERIFIED: web/src/middleware.ts:42-60].
- Production branch emits `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'`: [VERIFIED: web/src/middleware.ts:63-67].
- Middleware computes `isDev` from `process.env.NODE_ENV !== "production"`: [VERIFIED: web/src/middleware.ts:92-95].
- The compiled edge chunk contains `const isDev = ("TURBOPACK compile-time value", "development") !== "production"`: [VERIFIED: web/.next/server/edge/chunks/[root-of-the-server]__8978dbac._.js:93].
- `package.json` defines `build: next build` and `start: next start`: [VERIFIED: web/package.json:5-11].

### 7.2 Root cause status

- **CONFIRMED:** the served response matched the development CSP branch, and the compiled edge chunk used by the app contains a development compile-time value.
- **NOT ESTABLISHED:** which command/process served port 3000 during the saved run. The saved run artifact does not capture the listening process command line.
- **NOT ESTABLISHED:** why the development-compiled artifact was present. No build command/output from the run is available in the cited artifact.
- **CONFIRMED:** changing middleware source alone is not warranted by this evidence; the served artifact already contains the dev value.

### 7.3 Production-grade remedy

1. Make the production build explicit, e.g. `NODE_ENV=production npm run build`, and fail the pipeline when the variable is absent.
2. After build, inspect the compiled edge chunk and assert it does not contain the development compile-time value or dev CSP branch. Record build command, environment, and artifact hash.
3. Before Playwright starts, GET `/login` and assert the production CSP requirements from `csp-nonce.spec.ts`.
4. Distinguish preflight failure (`BLOCKED`/`UNVERIFIABLE` build provenance) from a CSP regression in a proven production build (`FAIL`).
5. Keep the existing E2E spec as the browser regression guard.
6. Gate changes require an owner-applied patch because `framework/gates/**` is immutable: [VERIFIED: AGENTS.md:55-80].

---

## 8. `/internal/trace` called without browser cookies — 2 failures

### 8.1 Evidence

- `/internal/trace` requires `get_current_user_dep`: [VERIFIED: backend/main.py:434-439].
- Backend tests assert anonymous access returns `401` and authenticated access returns `200`: [VERIFIED: backend/tests/test_system_endpoints_auth.py:20-34].
- `VAL-12` uses the top-level `request` fixture for the trace call: [VERIFIED: web/e2e/valuation-overhaul.spec.ts:233-242].
- The run shows `trace endpoint reachable` false at the `resp.ok()` assertion: [VERIFIED: framework/telemetry/browser/runs/20261126T150826Z/run.txt:1151-1166].
- Playwright documentation consulted during this review states:
  - `request` fixture: “Isolated APIRequestContext instance for each test.”
  - `page.request` / `browserContext.request`: same instance, same cookie jar as the browser context.
  - Sources: `https://playwright.dev/docs/api/class-fixtures`, `https://playwright.dev/docs/api-testing`, `https://playwright.dev/docs/api/class-apirequestcontext`.

### 8.2 Root cause status

- **CONFIRMED:** the endpoint requires authentication and the spec used an API context documented as isolated from the browser context.
- **CONFIRMED:** the failure occurs before any trace payload assertions.
- **NOT ESTABLISHED:** the exact HTTP status in the saved run. The artifact records only `resp.ok() === false`, not the status value.

### 8.3 Production-grade remedy

1. Change the positive trace check to `page.request.get(...)` or `page.context().request.get(...)` so it uses the browser context cookie jar.
2. If `TRACE_URL` is on a different host/domain, create an API context explicitly with matching `storageState` and verify cookie domain compatibility.
3. Keep a separate negative test asserting anonymous `GET /internal/trace → 401`.
4. Improve the failure message to report status and body rather than only “trace endpoint reachable”.
5. Do not remove authentication from `/internal/trace`; the backend tests define that protection as BE-01.

---

## 9. Cross-cutting constraints

A production-grade implementation must not:

- mark the 24 skips as green or delete them to improve the summary;
- weaken CSP or serve a development-compiled artifact to make `csp-nonce` pass;
- remove authentication from `/internal/trace`;
- increase fixture TTL so stale data is accepted for longer;
- restore a standalone `Gain/Loss %` card as a side effect of test repair; it would be a new product change requiring explicit approval;
- treat the 16 chart failures as proof that benchmark math is broken — their substantive assertions did not run;
- rerun the full 38-minute gate before cheap preflights and targeted specs are green;
- edit `framework/gates/**` as an agent.

---

## 10. Verification plan after remedies are implemented

Run in this order; stop at the first red result.

1. **Preflight**
   - Confirm credentials from secrets or explicitly record `BLOCKED`.
   - Decode the generated `__session` JWT and assert TTL against run budget.
   - GET `/login` against the production artifact and assert nonce CSP.
   - Assert fixture manifest identity and seeded IDs against the current session.
2. **Targeted specs**
   - `csp-nonce.spec.ts`
   - `real_browser_watchlist.spec.ts`
   - `valuation-overhaul.spec.ts`
   - `portfolio-overview.spec.ts`
   - `_probe_layer1_payload.spec.ts`, `_probe_period_timing.spec.ts`, `_probe_timeframe_latency.spec.ts`, `benchmark-timeline-invariance.spec.ts`, `portfolio-benchmark-axis-repro.spec.ts`, `portfolio-performance-axis.spec.ts`, `portfolio-performance-toggle.spec.ts`
   - `e2e-flow.spec.ts`, `fixture-backed-journey.spec.ts`, `listing-identity.spec.ts`, `csv-import-realstack.spec.ts`
3. **Full gate**
   - `bash framework/gates/g6_browser.sh` with no selection.
   - Record exit code, `run.txt`, screenshots, and stack probe.
   - Target evidence: zero skips, zero failures, exit `0`, all configured projects/viewports included.
4. **Agentic-layer regression checks**
   - `python -m pytest agentic_runtime\tests -q`
   - `python -m agentic_runtime.conformance`
   - `python framework\security\check_enforcement_plane.py`

These commands have not been rerun in this review pass. The last durable browser result remains `42 failed`, `24 skipped`, `368 passed`, exit `3`.

---

## 11. Decision and uncertainty register

| Item | Status | Evidence or required action |
| --- | --- | --- |
| All 42 failures mapped to observed surfaces | CONFIRMED as accounting | Counts sum to 42; see section 1 |
| Twelve auth failures directly show 401 or missing credentials | CONFIRMED | Section 3.1 |
| `E2E-03` specifically received the same 401 body | NOT ESTABLISHED | Its artifact shows failed-watchlist DOM, not an API status |
| Fresh credentials would make all 14 pass | NOT ESTABLISHED | No fresh authenticated run was performed |
| Lazy heading absent before intersection | CONFIRMED | `LazyPerformanceChart` skeleton path has no heading |
| Why `IntersectionObserver` did not fire | NOT ESTABLISHED | No observer-level diagnostic in saved artifact |
| Benchmark/axis logic is wrong | NOT ESTABLISHED | Assertions never ran in the 16 chart-group failures |
| Authoritative `/portfolio` KPI contract | RESOLVED FOR THIS REPAIR | Current committed source: hero `Total Value` + four KPI cards with gain % as `Total Gain/Loss` sub-value; separated-card expectation is a gitignored stale spec/old snapshot |
| 50 links came from watchlist mutation or selector scope | NOT ESTABLISHED | Only aggregate count captured |
| Dev CSP branch was served | CONFIRMED | Response and compiled chunk agree |
| Server process serving port 3000 during run | NOT ESTABLISHED | Not captured in saved artifact |
| Why dev-compiled artifact was selected | NOT ESTABLISHED | No build command/output in saved artifact |
| Trace endpoint requires auth | CONFIRMED | Backend source and tests |
| Exact trace response status in run | NOT ESTABLISHED | Run logs only `resp.ok() === false` |
| Working meaning of “amp” | RESOLVED FROM CONTEXT | No canonical acronym in tracked files; repository names the six-plane agentic framework/runtime, which is the subject under review |
| Full browser gate after remedies | NOT RUN | 38.3m previously; targeted checks must be green first |
