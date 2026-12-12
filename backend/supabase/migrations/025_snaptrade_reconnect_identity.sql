-- 025_snaptrade_reconnect_identity.sql
-- Reconnect support for the SnapTrade integration (design §5.3, R-17).
--
-- WHY THIS EXISTS
--   024 modelled a connection as one-shot: `portfolio_accounts.account_external_id`
--   held the vendor's `Account.id`, which SnapTrade regenerates when a connection
--   is deleted and re-added. A reconnect therefore created a second portfolio
--   account and re-imported the full history under fresh idempotency keys.
--
--   The application now treats the *brokerage account* as durable and the
--   *connection* as replaceable:
--
--     * `portfolio_accounts.account_external_id` holds a provider-stable key
--       `snaptrade:<identity_source>:<identity_value>` (§5.3 ranking);
--     * a reconnect rebinds the existing `portfolio_broker_accounts` row to the
--       new connection and `Account.id` instead of inserting a new account;
--     * the replaced connection is marked `superseded` locally so its webhooks
--       and refreshes cannot compete with the authoritative link.
--
--   No row is deleted and no history is rewritten. The only schema change is the
--   new `superseded` status value; identity lives in existing columns.
--
-- ROLLBACK
--   -- Only after ensuring no connection row uses the value:
--   UPDATE public.portfolio_brokerage_connections SET status = 'revoked'
--     WHERE status = 'superseded';
--   ALTER TABLE public.portfolio_brokerage_connections
--     DROP CONSTRAINT IF EXISTS portfolio_brokerage_connections_status_check;
--   ALTER TABLE public.portfolio_brokerage_connections
--     ADD CONSTRAINT portfolio_brokerage_connections_status_check
--     CHECK (status IN ('active','degraded','revoked','error'));

-- 6.1 ------------------------------------------------- connection status values
DO $status$
BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'portfolio_brokerage_connections_status_check'
  ) THEN
    ALTER TABLE public.portfolio_brokerage_connections
      DROP CONSTRAINT portfolio_brokerage_connections_status_check;
  END IF;

  ALTER TABLE public.portfolio_brokerage_connections
    ADD CONSTRAINT portfolio_brokerage_connections_status_check
    CHECK (status IN ('active','degraded','revoked','superseded','error'));
END
$status$;
