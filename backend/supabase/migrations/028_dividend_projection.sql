-- 028_dividend_projection.sql
-- Deduplicate portfolio_dividends and make the projection idempotent.
--
-- WHY THIS EXISTS
--   portfolio_dividends had no unique key. Every CSV re-import appended another
--   copy of every dividend: account 9 held 7,416 rows for 825 distinct payments
--   (nine copies of each), and the overview summed all of them.
--
--   SnapTrade accounts had no rows at all. The only writer was
--   `_extract_dividends`, which reads the frozen `portfolio_transactions`
--   table. Live accounts write `portfolio_events`, not that table, so their
--   dividends never reached the overview or the Dividends tab.
--
--   This migration:
--     1. removes duplicate derived rows (keeps the lowest dividend_id),
--     2. adds unique keys for CSV rows (account_id, transaction_id) and live
--        rows (account_id, event_id),
--     3. adds the event_id column the live projection writes.
--
--   `portfolio_dividends` is a derived table. The source of truth is
--   `portfolio_transactions` / `portfolio_events`, so a removed duplicate can
--   always be regenerated; nothing primary is deleted.
--
-- IDEMPOTENT: every statement is a no-op when re-applied.
--
-- ROLLBACK
--   ALTER TABLE public.portfolio_dividends DROP CONSTRAINT IF EXISTS uq_portfolio_dividends_transaction;
--   ALTER TABLE public.portfolio_dividends DROP CONSTRAINT IF EXISTS uq_portfolio_dividends_event;
--   ALTER TABLE public.portfolio_dividends DROP CONSTRAINT IF EXISTS fk_portfolio_dividends_event;
--   ALTER TABLE public.portfolio_dividends DROP COLUMN IF EXISTS event_id;
--   Dropping the keys restores the old (duplicate-prone) state; it does not
--   restore the duplicate rows.

ALTER TABLE public.portfolio_dividends
  ADD COLUMN IF NOT EXISTS event_id uuid;

-- 1. CSV duplicates: one row per (account, transaction). Keep the oldest id.
DELETE FROM public.portfolio_dividends a
USING public.portfolio_dividends b
WHERE a.dividend_id > b.dividend_id
  AND a.account_id = b.account_id
  AND a.transaction_id IS NOT NULL
  AND a.transaction_id = b.transaction_id;

-- 2. Rows with no transaction id (legacy/manual) dedupe on the natural key.
DELETE FROM public.portfolio_dividends a
USING public.portfolio_dividends b
WHERE a.dividend_id > b.dividend_id
  AND a.account_id = b.account_id
  AND a.transaction_id IS NULL
  AND b.transaction_id IS NULL
  AND a.symbol = b.symbol
  AND a.payment_date = b.payment_date
  AND a.amount = b.amount
  AND a.currency = b.currency;

-- 3. Unique keys. Postgres treats NULLs as distinct, so CSV rows (event_id
--    NULL) and live rows (transaction_id NULL) coexist under both constraints.
DO $dividend_keys$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'uq_portfolio_dividends_transaction'
  ) THEN
    ALTER TABLE public.portfolio_dividends
      ADD CONSTRAINT uq_portfolio_dividends_transaction
      UNIQUE (account_id, transaction_id);
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'uq_portfolio_dividends_event'
  ) THEN
    ALTER TABLE public.portfolio_dividends
      ADD CONSTRAINT uq_portfolio_dividends_event
      UNIQUE (account_id, event_id);
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'fk_portfolio_dividends_event'
  ) THEN
    ALTER TABLE public.portfolio_dividends
      ADD CONSTRAINT fk_portfolio_dividends_event
      FOREIGN KEY (event_id)
      REFERENCES public.portfolio_events(id)
      ON DELETE CASCADE;
  END IF;
END
$dividend_keys$;

CREATE INDEX IF NOT EXISTS idx_portfolio_dividends_event
  ON public.portfolio_dividends(event_id);

COMMENT ON COLUMN public.portfolio_dividends.event_id IS
  'The portfolio_events row a live (SnapTrade) dividend was projected from. '
  'NULL for CSV rows, which carry transaction_id instead.';
