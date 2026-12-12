status: complete
title: Implement the production-grade remedies in BROWSER_FAILURE_ROOT_CAUSE_ANALYSIS.md
files_or_components:
  - web/src/features/portfolio/components/OverviewTab.tsx
  - web/src/features/portfolio/components/LazyPerformanceChart.tsx
  - web/src/features/portfolio/components/PortfolioPerformanceChart.tsx
  - web/src/features/portfolio/contracts/kpi.ts
  - web/src/__tests__/OverviewTab.test.tsx
  - web/src/__tests__/LazyPerformanceChart.test.tsx
  - web/e2e/helpers.ts
  - web/e2e/portfolio-overview.spec.ts
  - web/e2e/fixture.ts
  - web/e2e/global-setup.ts
  - web/e2e/real_browser_watchlist.spec.ts
  - web/e2e/valuation-overhaul.spec.ts
  - web/docs/portfolio-dashboard-overview-feasibility.md
acceptance_criteria:
  - AC-1 [unit] LazyPerformanceChart renders a stable panel, heading, and test id before IntersectionObserver fires, and mounts the chart body immediately when IntersectionObserver is unavailable
  - AC-2 [unit] OverviewTab exposes one shared KPI contract: total-value hero, four KPI cards, and gain percentage as the Total Gain/Loss sub-value
  - AC-3 [browser] at 375px /portfolio shows the stable performance heading and KPI test ids before the chart body, then renders the Recharts SVG after intersection
  - AC-4 [e2e] RB-02 asserts the seeded security IDs inside the scoped watchlist container and no longer uses a page-wide link count
  - AC-5 [e2e] fixture preflight rejects a manifest whose run_id or session identity differs from the current run, without extending the 24-hour TTL
  - AC-6 [e2e] VAL-12 calls the trace endpoint with the browser context cookie jar and reports status plus body when the response is not ok
  - AC-7 [browser] csp-nonce passes only against a production build with a nonce CSP; absent credentials or build provenance is recorded as unverifiable, not pass
  - AC-8 [static] a production build artifact contains no development compile-time marker in the compiled edge chunk
  - AC-9 [browser] the full G6 gate exits 0 with zero failures, zero skips, and all configured projects when credentials and production build provenance are supplied
discovery:
  - code [VERIFIED: BROWSER_FAILURE_ROOT_CAUSE_ANALYSIS.md:100-162] chart and KPI surfaces have stable-shell and contract remedies
  - code [VERIFIED: BROWSER_FAILURE_ROOT_CAUSE_ANALYSIS.md:166-248] fixture, CSP, and trace surfaces have explicit remedies
  - architecture [VERIFIED: web/playwright.config.ts:9-42] browser specs run in two viewport projects through one Playwright config
  - design [VERIFIED: web/src/__tests__/OverviewTab.test.tsx:106-119] component tests already assert the current five-card contract
  - environment [VERIFIED: web/.env.e2e:7-14] E2E credentials were intentionally absent in the discovery checkout; the verified run uses an owner-provided external env file instead
  - data [VERIFIED: BROWSER_FAILURE_IMPLEMENTATION_EVIDENCE.md:25-30] the fixture manifest carries run_id and fixture.ts now fails closed when E2E_RUN_ID does not match it
reuse:
  - KPI labels and test ids -> NEW: web/src/features/portfolio/contracts/kpi.ts because component and E2E layers need one authoritative source
  - chart readiness helpers -> web/e2e/helpers.ts
  - fixture ownership check -> web/e2e/fixture.ts
  - CSP browser regression guard -> web/e2e/csp-nonce.spec.ts
open_questions:
  - Resolved: credentials were supplied through the owner env file and a production build artifact was proven before the final run.

verification:
  - AC-1/AC-2 [unit] `9 passed` for LazyPerformanceChart and OverviewTab contracts [VERIFIED: BROWSER_FAILURE_IMPLEMENTATION_EVIDENCE.md:45-49]
  - AC-8 [static] production artifact contained no development compile-time marker [VERIFIED: BROWSER_FAILURE_IMPLEMENTATION_EVIDENCE.md:63-67]
  - AC-3/AC-4/AC-5/AC-6/AC-7/AC-9 [browser] full no-selection G6 passed with all configured projects and zero skipped tests [VERIFIED: verification_output/final_g6_evidence.txt:2-13]
  - Migration 023 was applied to real Supabase after explicit owner authorization, with rehearsal, row-count, grant, view, and post-apply write proofs [VERIFIED: verification_output/final_g6_evidence.txt:42-45] [VERIFIED: verification_output/real_db_migration_023_production_evidence.txt:50-61]
