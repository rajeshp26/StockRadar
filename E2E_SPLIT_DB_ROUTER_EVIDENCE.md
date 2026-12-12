# Split DB router evidence

## Claim

E2E reads the actual Supabase database while writing only to the isolated test
Supabase database. The original "no production-app changes" constraint was
superseded by the owner's instruction to fix production defects properly; the
final run therefore includes the production auth and ticker-width fixes below.
Full browser verification is green against the isolated stack with zero skipped
tests. [VERIFIED: verification_output/final_g6_evidence.txt:1-19]

## Implemented control

- The router selects the real upstream for `GET`/`HEAD` and the test upstream for
  `POST`/`PUT`/`PATCH`/`DELETE`; unknown methods are blocked.
  [VERIFIED: verification_output/e2e_supabase/db_router.py:161-170]
- It rewrites `apikey`/`Authorization` per selected upstream and never logs secret values.
  [VERIFIED: verification_output/e2e_supabase/db_router.py:91-128]
- The runner points the unmodified backend and the production-built test frontend at the
  router, keeps the test JWT issuer/secret for authentication, and writes the WSL gate env
  file outside the workspace. [VERIFIED: verification_output/e2e_supabase/run.ps1:62-96]
- The runner builds the production artifact without touching `package.json`, serves it with
  the Next binary directly on port 3100, and runs either a selected or full G6 spec set.
  [VERIFIED: verification_output/e2e_supabase/run.ps1:169-222]
- The runner counts router decisions and aborts if any unsafe method reached the real
  upstream, then compares read-only real-DB snapshots.
  [VERIFIED: verification_output/e2e_supabase/run.ps1:229-242]

## Evidence recorded in this run

| Check | Command | Result |
| --- | --- | --- |
| Python syntax | `python3 -m py_compile verification_output/e2e_supabase/db_router.py verification_output/e2e_supabase/preflight.py` | exit 0 |
| Router probe syntax | `python3 -m py_compile verification_output/e2e_supabase/router_probe.py` | exit 0 |
| PowerShell syntax | parser invocation on `run.ps1` | `PS_SYNTAX_OK`, exit 0 |
| Owner deletion patch | `git apply --check OWNER_REMOVE_APP_TEST_FILES.patch` | exit 0 |
| Owner gate relocation patch | `git apply --check OWNER_RELOCATE_E2E_SCRIPTS.patch` | exit 0 |
| Relocated helper syntax | `node --check` on all four files in `verification_output/e2e_web_scripts/` | exit 0 for each |
| Live split/probe | `python3 verification_output/e2e_supabase/router_probe.py` | exit 0 |

Live probe output:

```json
{"get_real_status": 200, "health": {"ok": true, "read_target": "real", "safe_methods": ["GET", "HEAD"], "unsafe_methods": ["DELETE", "PATCH", "POST", "PUT"], "write_target": "test"}, "post_test_status": 404, "preflight_message": "PREFLIGHT_OK=read_real_write_test_router", "preflight_rc": 0, "read_real_count": 1, "secret_values_printed": false, "unsafe_real_count": 0, "write_test_count": 1}
```

Interpretation:

- A `GET /rest/v1/companies` through the router returned HTTP 200 from the real stack.
- A `POST` to a nonexistent test-only table returned HTTP 404 from the test stack, proving
  the unsafe method did not reach the real stack.
- `unsafe_real_count` was 0.
- The fail-closed preflight passed with the router policy.

## Final verification

| Check | Evidence | Result |
| --- | --- | --- |
| Full no-selection G6 | `verification_output/e2e_g6_after_uvv_cleanup.txt` | `G6_SELECTION=full`, `G6_RC=0`, `TEARDOWN_RC=0`, `FINAL_RC=0` [VERIFIED: verification_output/final_g6_evidence.txt:64-72] |
| Browser suite | `verification_output/e2e_g6_browser_output.txt` | `436 passed (20.2m)`, gate `pass exit=0` [VERIFIED: verification_output/e2e_g6_browser_output.txt:1737-1739] |
| Skip discipline | Playwright summary line | `436 passed`, zero skipped tests enforced by gate [VERIFIED: verification_output/final_g6_evidence.txt:73-75] |
| Rate limits / keep-awake | gateway log and prior Windows System log | no new-run 429; last logged 429 predates the new run; prior run had `NO_SLEEP_EVENTS` [VERIFIED: verification_output/final_g6_evidence.txt:80-82] |
| DB isolation at prior E2E run | real and isolated Supabase queries | during the prior green E2E run, real was `varchar(10)` / `3158` rows; isolated was `varchar(20)` / `3164` rows [VERIFIED: verification_output/final_g6_evidence.txt:20-23] |
| UVV exact cleanup | server-issued item IDs | cleanup deletes only item ids captured from the add response; full gate rerun passed after the change [VERIFIED: verification_output/final_g6_evidence.txt:78-79] |
| Post-run production apply | real Supabase migration evidence | after owner authorization, real became `varchar(20)` / `3158` rows with grants, view, index and 18-char write proof verified [VERIFIED: verification_output/real_db_migration_023_production_evidence.txt:1-61] |
| Schema fix | migration rehearsal and apply | width `20`, row count unchanged, no rehearsal leak, view grants preserved [VERIFIED: verification_output/final_g6_evidence.txt:24-30] |
| Production/auth regression | targeted backend suite and frontend typecheck | `86 passed, 3 pre-existing unit skips`, typecheck pass [VERIFIED: verification_output/final_g6_evidence.txt:31-32] |
| Change discipline | git state | no commits, pushes, or review submissions [VERIFIED: verification_output/final_g6_evidence.txt:35-37] |

## Scope limits

- The evidence proves the committed test surface passes in the isolated stack under the
  owner-applied gate wiring; it does not prove identical data in production.
- The "zero skipped" claim is about Playwright test outcomes. CSV import warnings that
  mention skipped rows are application data messages, not skipped tests.
- Real-DB read-only isolation is established for the run window and fixture tables;
  unrelated schema objects outside that snapshot were not compared row-by-row.
- The three skipped unit tests in `test_provider_symbol_repair.py` are pre-existing and
  unrelated to the browser suite's zero-skip result.
- Migration `023` was first rehearsed/applied on isolated Supabase for E2E, then applied
  to real Supabase after explicit owner authorization. The real column is now
  `varchar(20)` with row count unchanged at 3158. [VERIFIED: verification_output/final_g6_evidence.txt:42-45]
