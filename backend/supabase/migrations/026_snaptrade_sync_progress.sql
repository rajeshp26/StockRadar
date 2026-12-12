-- 026_snaptrade_sync_progress.sql
-- Live progress for an in-flight SnapTrade sync (design §6.5, §7.5 step H,
-- §16.3).
--
-- WHY THIS EXISTS
--   `portfolio_sync_runs` recorded counters only when the run finished, so a
--   client polling `GET /portfolio/snaptrade/sync/{run_id}` saw
--   `status=running` with every counter at zero until it jumped to a terminal
--   state. The connections list had no way to tell the user which account was
--   importing or how far through the transaction pages it was.
--
--   Two additive columns make the live stage observable:
--     phase            current step (`activities`, `positions`, `events`,
--                      `balances`, `finalizing`, `done`)
--     activities_total vendor-reported transaction count for the run's window,
--                      so `activities_fetched / activities_total` is a real
--                      fraction, not an invented one
--
--   Counters (`activities_fetched`, `events_appended`, ...) already exist and are
--   now updated as the run advances rather than only at completion.
--
-- IDEMPOTENT: every statement is a no-op when re-applied.
--
-- ROLLBACK
--   ALTER TABLE public.portfolio_sync_runs DROP COLUMN IF EXISTS phase;
--   ALTER TABLE public.portfolio_sync_runs DROP COLUMN IF EXISTS activities_total;
--   Dropping them only removes progress visibility; the audit data stays.

ALTER TABLE public.portfolio_sync_runs
  ADD COLUMN IF NOT EXISTS phase text;

ALTER TABLE public.portfolio_sync_runs
  ADD COLUMN IF NOT EXISTS activities_total integer;

COMMENT ON COLUMN public.portfolio_sync_runs.phase IS
  'Current sync step while running: activities|positions|events|balances|finalizing; done once terminal';

COMMENT ON COLUMN public.portfolio_sync_runs.activities_total IS
  'Vendor pagination.total for the run window; denominator for activities progress';

-- PostgREST caches the schema at its first request. Re-applying this migration
-- must make the new columns visible to the API's select("*") without a restart.
NOTIFY pgrst, 'reload schema';
