-- 024_snaptrade_integration.sql
-- Additive schema for the SnapTrade brokerage integration (design §6).
--
-- WHY THIS EXISTS
--   The portfolio read model (portfolio_holdings / portfolio_transactions) was
--   built for CSV ingestion. SnapTrade supplies positions, balances and
--   activities from three separate endpoints with their own freshness and
--   failure modes, so the sync needs its own audit tables:
--
--     connections       one row per brokerage authorization
--     broker_accounts   SnapTrade account -> portfolio_accounts, + authority flag
--     sync_runs         one row per sync attempt, carries `partial`
--     broker_positions  as-of position snapshot (audit + merge source)
--     broker_cash       as-of cash per currency per sync run
--     webhook_deliveries replay protection by webhookId
--
--   No existing table or column is altered. Every statement is idempotent so the
--   migration can be applied twice without changing state.
--
-- ROLLBACK
--   DROP TABLE IF EXISTS public.portfolio_webhook_deliveries;
--   DROP TABLE IF EXISTS public.portfolio_broker_cash;
--   DROP TABLE IF EXISTS public.portfolio_broker_positions;
--   DROP TABLE IF EXISTS public.portfolio_sync_runs;
--   DROP TABLE IF EXISTS public.portfolio_broker_accounts;
--   DROP TABLE IF EXISTS public.portfolio_brokerage_connections;
--   ALTER TABLE public.portfolio_accounts DROP CONSTRAINT IF EXISTS uq_portfolio_accounts_identity;
--   DELETE FROM public.portfolio_brokerages WHERE brokerage_code = 'snaptrade';
--   Safe only after the SnapTrade integration is disabled: dropping these tables
--   discards positions/cash audit history, but portfolio_holdings and the event
--   log remain, so the account reverts to replay-derived state.

-- 6.1 ---------------------------------------------------------------- connections
CREATE TABLE IF NOT EXISTS public.portfolio_brokerage_connections (
  connection_id              serial PRIMARY KEY,
  user_id                    integer NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
  provider                   text NOT NULL DEFAULT 'snaptrade'
                             CHECK (provider IN ('snaptrade')),
  snaptrade_user_id          text NOT NULL,
  user_secret_ciphertext     text,
  snaptrade_authorization_id text,
  institution_name           text,
  status                     text NOT NULL DEFAULT 'active'
                             CHECK (status IN ('active','degraded','revoked','error')),
  last_webhook_at            timestamptz,
  created_at                 timestamptz NOT NULL DEFAULT now(),
  updated_at                 timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_connection_authorization UNIQUE (user_id, snaptrade_authorization_id)
);

-- 6.2 ------------------------------------------------------------- broker accounts
CREATE TABLE IF NOT EXISTS public.portfolio_broker_accounts (
  broker_account_id      serial PRIMARY KEY,
  connection_id          integer NOT NULL REFERENCES public.portfolio_brokerage_connections(connection_id) ON DELETE CASCADE,
  account_id             integer NOT NULL REFERENCES public.portfolio_accounts(account_id) ON DELETE CASCADE,
  snaptrade_account_id   text NOT NULL,
  institution_account_id text,
  display_name           text,
  masked_number          text,
  account_category       text,
  account_status         text,
  identity_source        text NOT NULL DEFAULT 'snaptrade_account_id'
                         CHECK (identity_source IN ('institution_account_id','number','snaptrade_account_id')),
  identity_value         text NOT NULL,
  is_paper               boolean NOT NULL DEFAULT false,
  sync_status            jsonb,
  position_authority     boolean NOT NULL DEFAULT true,
  activities_cursor      date,
  positions_synced_at    timestamptz,
  balances_synced_at     timestamptz,
  created_at             timestamptz NOT NULL DEFAULT now(),
  updated_at             timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_broker_account UNIQUE (connection_id, snaptrade_account_id),
  CONSTRAINT uq_broker_account_portfolio UNIQUE (account_id)
);
CREATE INDEX IF NOT EXISTS idx_broker_accounts_account
  ON public.portfolio_broker_accounts(account_id);
CREATE INDEX IF NOT EXISTS idx_broker_accounts_identity
  ON public.portfolio_broker_accounts(identity_source, identity_value);

-- 6.5 ---------------------------------------------------------------- sync runs
-- Created before broker_positions / broker_cash because both reference it.
CREATE TABLE IF NOT EXISTS public.portfolio_sync_runs (
  sync_run_id            bigserial PRIMARY KEY,
  broker_account_id      integer NOT NULL REFERENCES public.portfolio_broker_accounts(broker_account_id) ON DELETE CASCADE,
  trigger                text NOT NULL
                         CHECK (trigger IN ('initial','webhook','scheduled','manual')),
  status                 text NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending','running','completed','partial','failed')),
  window_start           date,
  window_end             date,
  activities_page_offset integer NOT NULL DEFAULT 0,
  activities_fetched     integer NOT NULL DEFAULT 0,
  events_appended        integer NOT NULL DEFAULT 0,
  positions_fetched      integer NOT NULL DEFAULT 0,
  holdings_written       integer NOT NULL DEFAULT 0,
  unsupported_types      jsonb NOT NULL DEFAULT '[]'::jsonb,
  warnings               jsonb NOT NULL DEFAULT '[]'::jsonb,
  stale_upstream         boolean NOT NULL DEFAULT false,
  error_message          text,
  started_at             timestamptz NOT NULL DEFAULT now(),
  completed_at           timestamptz
);
CREATE INDEX IF NOT EXISTS idx_sync_runs_account
  ON public.portfolio_sync_runs(broker_account_id, started_at DESC);

-- 6.3 ------------------------------------------------------------ broker positions
CREATE TABLE IF NOT EXISTS public.portfolio_broker_positions (
  id                     bigserial PRIMARY KEY,
  broker_account_id      integer NOT NULL REFERENCES public.portfolio_broker_accounts(broker_account_id) ON DELETE CASCADE,
  sync_run_id            bigint REFERENCES public.portfolio_sync_runs(sync_run_id) ON DELETE CASCADE,
  as_of                  timestamptz NOT NULL,
  symbol                 text,
  instrument_kind        text,
  units                  numeric(20,6),
  price                  numeric(20,6),
  cost_basis             numeric(20,6),
  average_purchase_price numeric(20,6),
  currency               text,
  opening_date           date,
  cash_equivalent        boolean NOT NULL DEFAULT false,
  skip_reason            text,
  raw_position           jsonb NOT NULL,
  created_at             timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_broker_positions_batch
  ON public.portfolio_broker_positions(sync_run_id, symbol);
CREATE INDEX IF NOT EXISTS idx_broker_positions_lookup
  ON public.portfolio_broker_positions(broker_account_id, as_of DESC);

-- 6.4 ---------------------------------------------------------------- broker cash
CREATE TABLE IF NOT EXISTS public.portfolio_broker_cash (
  id                 bigserial PRIMARY KEY,
  broker_account_id  integer NOT NULL REFERENCES public.portfolio_broker_accounts(broker_account_id) ON DELETE CASCADE,
  sync_run_id        bigint REFERENCES public.portfolio_sync_runs(sync_run_id) ON DELETE CASCADE,
  as_of              timestamptz NOT NULL,
  currency           text NOT NULL,
  cash               numeric(20,2) NOT NULL DEFAULT 0,
  buying_power       numeric(20,2),
  source             text NOT NULL DEFAULT 'balances'
                     CHECK (source IN ('balances','cash_equivalent_position')),
  created_at         timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_broker_cash_batch
  ON public.portfolio_broker_cash(sync_run_id, currency, source);

-- 17.2 ------------------------------------------ portfolio_accounts uniqueness
-- `get_or_create_account` already assumes this invariant but no constraint
-- enforced it. Add it here, but refuse to apply while duplicate groups exist:
-- silently skipping the constraint would leave the race in place, and deleting
-- accounts is a human decision, never a migration side effect.
DO $unique_accounts$
DECLARE
  duplicate_groups integer;
BEGIN
  SELECT count(*) INTO duplicate_groups
  FROM (
    SELECT 1
    FROM public.portfolio_accounts
    WHERE account_external_id IS NOT NULL
    GROUP BY user_id, brokerage_id, account_external_id
    HAVING count(*) > 1
  ) duplicates;

  IF duplicate_groups > 0 THEN
    RAISE EXCEPTION
      '024: % duplicate (user_id, brokerage_id, account_external_id) group(s) in '
      'portfolio_accounts. Merge or retire them before applying (design §17).',
      duplicate_groups;
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'uq_portfolio_accounts_identity'
  ) THEN
    ALTER TABLE public.portfolio_accounts
      ADD CONSTRAINT uq_portfolio_accounts_identity
      UNIQUE (user_id, brokerage_id, account_external_id);
  END IF;
END
$unique_accounts$;

-- 17.3 ------------------------------------------------------- brokerage row
-- The SnapTrade row is inactive as a CSV brokerage (no parser); it exists so
-- portfolio_accounts has a brokerage_id to point at.
INSERT INTO public.portfolio_brokerages
  (brokerage_code, brokerage_name, country_code, is_active, parser_class)
SELECT 'snaptrade', 'SnapTrade', 'CA', false, NULL
WHERE NOT EXISTS (
  SELECT 1 FROM public.portfolio_brokerages WHERE brokerage_code = 'snaptrade'
);

-- 6.6 -------------------------------------------------------- webhook deliveries
CREATE TABLE IF NOT EXISTS public.portfolio_webhook_deliveries (
  webhook_id   text PRIMARY KEY,
  provider     text NOT NULL DEFAULT 'snaptrade',
  event_type   text NOT NULL,
  account_id   text,
  event_ts     timestamptz NOT NULL,
  received_at  timestamptz NOT NULL DEFAULT now(),
  payload_hash text NOT NULL
);

-- RLS + grants (mirrors migration 008): service_role owns writes; authenticated
-- may read the connection/account mapping it is allowed to see. The audit and
-- webhook tables stay service_role-only.
ALTER TABLE public.portfolio_brokerage_connections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.portfolio_broker_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.portfolio_sync_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.portfolio_broker_positions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.portfolio_broker_cash ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.portfolio_webhook_deliveries ENABLE ROW LEVEL SECURITY;

GRANT SELECT, INSERT, UPDATE, DELETE ON public.portfolio_brokerage_connections TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.portfolio_broker_accounts TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.portfolio_sync_runs TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.portfolio_broker_positions TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.portfolio_broker_cash TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.portfolio_webhook_deliveries TO service_role;

GRANT SELECT ON public.portfolio_brokerage_connections TO authenticated;
GRANT SELECT ON public.portfolio_broker_accounts TO authenticated;

GRANT USAGE, SELECT ON SEQUENCE public.portfolio_brokerage_connections_connection_id_seq TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.portfolio_broker_accounts_broker_account_id_seq TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.portfolio_sync_runs_sync_run_id_seq TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.portfolio_broker_positions_id_seq TO service_role;
GRANT USAGE, SELECT ON SEQUENCE public.portfolio_broker_cash_id_seq TO service_role;

DO $policies$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname = 'public' AND tablename = 'portfolio_brokerage_connections'
      AND policyname = 'service_role full access brokerage connections'
  ) THEN
    CREATE POLICY "service_role full access brokerage connections"
      ON public.portfolio_brokerage_connections FOR ALL
      USING (auth.role() = 'service_role') WITH CHECK (auth.role() = 'service_role');
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname = 'public' AND tablename = 'portfolio_broker_accounts'
      AND policyname = 'service_role full access broker accounts'
  ) THEN
    CREATE POLICY "service_role full access broker accounts"
      ON public.portfolio_broker_accounts FOR ALL
      USING (auth.role() = 'service_role') WITH CHECK (auth.role() = 'service_role');
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname = 'public' AND tablename = 'portfolio_sync_runs'
      AND policyname = 'service_role full access sync runs'
  ) THEN
    CREATE POLICY "service_role full access sync runs"
      ON public.portfolio_sync_runs FOR ALL
      USING (auth.role() = 'service_role') WITH CHECK (auth.role() = 'service_role');
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname = 'public' AND tablename = 'portfolio_broker_positions'
      AND policyname = 'service_role full access broker positions'
  ) THEN
    CREATE POLICY "service_role full access broker positions"
      ON public.portfolio_broker_positions FOR ALL
      USING (auth.role() = 'service_role') WITH CHECK (auth.role() = 'service_role');
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname = 'public' AND tablename = 'portfolio_broker_cash'
      AND policyname = 'service_role full access broker cash'
  ) THEN
    CREATE POLICY "service_role full access broker cash"
      ON public.portfolio_broker_cash FOR ALL
      USING (auth.role() = 'service_role') WITH CHECK (auth.role() = 'service_role');
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname = 'public' AND tablename = 'portfolio_webhook_deliveries'
      AND policyname = 'service_role full access webhook deliveries'
  ) THEN
    CREATE POLICY "service_role full access webhook deliveries"
      ON public.portfolio_webhook_deliveries FOR ALL
      USING (auth.role() = 'service_role') WITH CHECK (auth.role() = 'service_role');
  END IF;
END
$policies$;
