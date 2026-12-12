-- 027_portfolio_account_links.sql
-- One logical account, two data sources (CSV import + live SnapTrade).
--
-- WHY THIS EXISTS
--   The CSV importer and the SnapTrade connector are two independent streams
--   for the same real-world brokerage account. They cannot share an event
--   stream (the same trade would be written twice), so each keeps its own
--   portfolio_accounts row and event history.
--
--   Without a link, both rows are "active" and the dashboard counts the same
--   holdings twice: a CSV TFSA and a live TFSA appear as two accounts. The
--   duplicate detector used to compare identity signals only, which is blind
--   for brokerages whose CSV export uses a different account handle than
--   SnapTrade's institution_account_id (Wealthsimple is one).
--
--   This migration adds the missing logical layer:
--     portfolio_accounts.data_source   which ingest path created the row
--     portfolio_account_links          confirmed/suggested pairing of the CSV
--                                      row and the live row for one account
--
--   The read model shows exactly one side of a confirmed link (the side named
--   by primary_side). Both sides keep syncing/importing; nothing is deleted.
--
-- IDEMPOTENT: every statement is a no-op when re-applied.
--
-- ROLLBACK
--   DROP TABLE IF EXISTS public.portfolio_account_links;
--   ALTER TABLE public.portfolio_accounts DROP COLUMN IF EXISTS data_source;
--   Dropping the link table forgets the logical pairing; it does not delete
--   either account or its history.

-- ---------------------------------------------------------------- data_source
ALTER TABLE public.portfolio_accounts
  ADD COLUMN IF NOT EXISTS data_source text;

UPDATE public.portfolio_accounts a
SET data_source = CASE
  WHEN EXISTS (
    SELECT 1 FROM public.portfolio_broker_accounts b
    WHERE b.account_id = a.account_id
  ) THEN 'snaptrade'
  ELSE 'csv_import'
END
WHERE a.data_source IS NULL;

ALTER TABLE public.portfolio_accounts
  ALTER COLUMN data_source SET DEFAULT 'csv_import';

ALTER TABLE public.portfolio_accounts
  ALTER COLUMN data_source SET NOT NULL;

DO $data_source_check$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'portfolio_accounts_data_source_check'
  ) THEN
    ALTER TABLE public.portfolio_accounts
      ADD CONSTRAINT portfolio_accounts_data_source_check
      CHECK (data_source IN ('csv_import', 'snaptrade'));
  END IF;
END
$data_source_check$;

COMMENT ON COLUMN public.portfolio_accounts.data_source IS
  'Ingest path that created the row: csv_import | snaptrade. Not the same as '
  'brokerage_id: both sources reference the same real-world account.';

-- ---------------------------------------------------------------- link table
CREATE TABLE IF NOT EXISTS public.portfolio_account_links (
  link_id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id            integer NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
  csv_account_id     bigint NOT NULL REFERENCES public.portfolio_accounts(account_id) ON DELETE CASCADE,
  live_account_id    bigint NOT NULL REFERENCES public.portfolio_accounts(account_id) ON DELETE CASCADE,
  status             text NOT NULL DEFAULT 'suggested'
                     CHECK (status IN ('suggested', 'confirmed', 'rejected')),
  primary_side       text NOT NULL DEFAULT 'live'
                     CHECK (primary_side IN ('csv', 'live')),
  match_method       text NOT NULL DEFAULT 'content'
                     CHECK (match_method IN ('identity', 'content', 'manual')),
  match_score        numeric(6,4),
  evidence           jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at         timestamptz NOT NULL DEFAULT now(),
  updated_at         timestamptz NOT NULL DEFAULT now(),
  decided_at         timestamptz,
  CONSTRAINT portfolio_account_links_distinct
    CHECK (csv_account_id <> live_account_id),
  CONSTRAINT portfolio_account_links_pair
    UNIQUE (csv_account_id, live_account_id)
);

CREATE INDEX IF NOT EXISTS idx_account_links_user_status
  ON public.portfolio_account_links(user_id, status);

CREATE INDEX IF NOT EXISTS idx_account_links_csv
  ON public.portfolio_account_links(csv_account_id);

CREATE INDEX IF NOT EXISTS idx_account_links_live
  ON public.portfolio_account_links(live_account_id);

-- One confirmed link per side. A CSV account may be paired with exactly one
-- live account and vice versa; a rejected suggestion must not block a later
-- confirmed pair, so the indexes are partial on status='confirmed'.
CREATE UNIQUE INDEX IF NOT EXISTS uq_account_links_confirmed_csv
  ON public.portfolio_account_links(csv_account_id)
  WHERE status = 'confirmed';

CREATE UNIQUE INDEX IF NOT EXISTS uq_account_links_confirmed_live
  ON public.portfolio_account_links(live_account_id)
  WHERE status = 'confirmed';

ALTER TABLE public.portfolio_account_links ENABLE ROW LEVEL SECURITY;

-- Supabase does not grant table privileges implicitly for DDL created outside
-- the dashboard. Mirror the grants the portfolio tables already carry.
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER
  ON public.portfolio_account_links
  TO anon, authenticated, service_role;

GRANT ALL PRIVILEGES
  ON public.portfolio_account_links
  TO postgres;

GRANT USAGE, SELECT
  ON SEQUENCE public.portfolio_account_links_link_id_seq
  TO anon, authenticated, service_role;

DO $link_policy$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname = 'public'
      AND tablename = 'portfolio_account_links'
      AND policyname = 'service_role full access account links'
  ) THEN
    CREATE POLICY "service_role full access account links"
      ON public.portfolio_account_links
      FOR ALL
      USING (auth.role() = 'service_role')
      WITH CHECK (auth.role() = 'service_role');
  END IF;
END
$link_policy$;

COMMENT ON TABLE public.portfolio_account_links IS
  'Logical pairing of the CSV-imported row (csv_account_id) and the live '
  'SnapTrade row (live_account_id) for one real-world brokerage account. '
  'Both streams keep writing; the read model exposes only primary_side.';

COMMENT ON COLUMN public.portfolio_account_links.status IS
  'suggested: matcher proposed it; confirmed: user accepted, exactly one side '
  'is shown; rejected: user declined and the matcher must not re-propose it.';

COMMENT ON COLUMN public.portfolio_account_links.primary_side IS
  'Which side the read model presents. Default live: current positions and '
  'cash come from SnapTrade; the CSV side is the historical source.';
