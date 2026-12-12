# E2E setup with zero production-app changes

This replaces the earlier production-server/production-build test path. The production app
source and app config are restored to `HEAD`. Everything below is test-only tooling under
`verification_output/` and `web/e2e/`.

## Topology

| Component | Address | Role |
| --- | --- | --- |
| Real Supabase | `http://127.0.0.1:54321` | Read-only for E2E; GET/HEAD only |
| Test Supabase | `http://127.0.0.1:55421` | All POST/PUT/PATCH/DELETE writes |
| Split DB router | `http://127.0.0.1:55430` | Method-based HTTP routing |
| Test backend | `http://127.0.0.1:8101` | Unmodified backend, env pointed at router |
| Test frontend | `http://localhost:3100` | Production Next build, no source changes |

The router forwards safe methods to real Supabase and unsafe methods to test Supabase. It
never falls back to the real DB for writes. It rewrites credentials per target so the
backend and browser keep using their normal Supabase clients.

## Owner steps

1. Remove the three test-only files that leaked into app source, relocate the E2E helpers
   out of `web/scripts`, and repoint G6 at the relocated preflight:

   ```powershell
   git apply --check .\OWNER_REMOVE_APP_TEST_FILES.patch
   git apply .\OWNER_REMOVE_APP_TEST_FILES.patch
   git apply --check .\OWNER_RELOCATE_E2E_SCRIPTS.patch
   git apply .\OWNER_RELOCATE_E2E_SCRIPTS.patch
   powershell.exe -ExecutionPolicy Bypass -File .\OWNER_REMOVE_WEB_SCRIPTS.ps1
   git update-index --refresh
   git status --porcelain -- web/src web/package.json web/scripts
   ```

   The last command must be empty. The `git update-index --refresh` clears a stale
   stat-only marker on `LazyPerformanceChart.tsx`; `git diff` already shows no content change.

2. Prove the router split:

   ```powershell
   python3 verification_output/e2e_supabase/router_probe.py
   ```

   Expected: JSON with `read_target=real`, `write_target=test`, `unsafe_real_count=0`,
   `read_real_count>=1`, `write_test_count>=1`. No credentials are printed.

3. Run a targeted browser check:

   ```powershell
   powershell.exe -ExecutionPolicy Bypass -File verification_output/e2e_supabase/run.ps1 -G6Selection 'web/e2e/real_browser_watchlist.spec.ts'
   ```

4. Only after the targeted run is green, run the full gate:

   ```powershell
   powershell.exe -ExecutionPolicy Bypass -File verification_output/e2e_supabase/run.ps1
   ```

## Evidence written by the runner

- `verification_output/e2e_g6_result.txt` — runner result codes and router counts
- `verification_output/e2e_supabase/logs/db-router.decisions.log` — method/path/target decisions
- `verification_output/e2e_supabase/REAL_DB_SNAPSHOT_BEFORE.json`
- `verification_output/e2e_supabase/REAL_DB_SNAPSHOT_AFTER.json`
- `verification_output/e2e_g6_browser_output.txt`
- `framework/telemetry/browser/runs/*/run.txt`

The runner fails if any POST/PUT/PATCH/DELETE is routed to the real DB or if the real-DB
snapshot changes.
