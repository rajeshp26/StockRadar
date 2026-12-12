-- 023_widen_companies_ticker_symbol.sql
-- Migration: widen companies.ticker_symbol from varchar(10) to varchar(20).
--
-- WHY THIS EXISTS
--   domain.listing_identity.normalize_symbol accepts 1-20 characters, and that
--   value is persisted to companies.ticker_symbol by ensure_company (and by the
--   company search/upsert path). The column was varchar(10), so any valid
--   listing whose provider ticker is 11-20 characters failed at write time with
--   "value too long for type character varying(10)". This is a schema/domain
--   contract mismatch, reproduced by the UVV typeahead: yfinance returns valid
--   18-character symbols that the column cannot store.
--
--   Widen the column to the domain maximum. securities.* identity columns are
--   unbounded text, so companies.ticker_symbol is the only affected column.
--
-- SAFETY
--   Increasing a varchar typmod is a metadata-only change in PostgreSQL: no
--   table rewrite, no data change, no index rebuild. The unique index on
--   (ticker_symbol, exchange) remains valid. Existing rows are all <= 8 chars,
--   so the change is backwards compatible with current data.
--
--   PostgreSQL refuses to alter a column used by a view. The dependent view
--   super_investor_current_holdings is captured dynamically (definition plus
--   exact current grants), dropped, and recreated after the alter. Nothing is
--   hard-coded about the view body or its privileges, so this is safe in an
--   environment whose grants differ from the local one.
--
-- ROLLBACK
--   DROP VIEW IF EXISTS public.super_investor_current_holdings;
--   ALTER TABLE public.companies
--     ALTER COLUMN ticker_symbol TYPE character varying(10);
--   CREATE VIEW public.super_investor_current_holdings AS
--     <definition captured from pg_get_viewdef before the downgrade>;
--   Re-grant the privileges captured before the downgrade.
--   Only safe after confirming no stored value exceeds 10 characters:
--     SELECT max(length(ticker_symbol)) FROM public.companies;
--   Widen again if any listing with an 11-20 character ticker is persisted.

DO $guard$
DECLARE
    current_width text;
    view_def text;
    has_view boolean;
    grant_row record;
BEGIN
    SELECT format_type(a.atttypid, a.atttypmod)
    INTO current_width
    FROM pg_attribute a
    WHERE a.attrelid = 'public.companies'::regclass
      AND a.attname = 'ticker_symbol'
      AND a.attnum > 0;

    IF current_width IS DISTINCT FROM 'character varying(20)' THEN
        has_view := to_regclass('public.super_investor_current_holdings') IS NOT NULL;

        IF has_view THEN
            CREATE TEMP TABLE IF NOT EXISTS _migration_023_view_grants
                ON COMMIT DROP AS
            SELECT DISTINCT grantee, privilege_type
            FROM information_schema.role_table_grants
            WHERE table_schema = 'public'
              AND table_name = 'super_investor_current_holdings';

            SELECT pg_get_viewdef(
                'public.super_investor_current_holdings'::regclass, true
            ) INTO view_def;
            DROP VIEW public.super_investor_current_holdings;
        END IF;

        ALTER TABLE public.companies
            ALTER COLUMN ticker_symbol TYPE character varying(20);

        IF has_view THEN
            EXECUTE 'CREATE VIEW public.super_investor_current_holdings AS ' || view_def;
            FOR grant_row IN
                SELECT grantee, privilege_type FROM _migration_023_view_grants
            LOOP
                EXECUTE format(
                    'GRANT %s ON public.super_investor_current_holdings TO %I',
                    grant_row.privilege_type, grant_row.grantee
                );
            END LOOP;
            DROP TABLE _migration_023_view_grants;
        END IF;
    END IF;
END
$guard$;

COMMENT ON COLUMN public.companies.ticker_symbol IS
    'Issuer ticker symbol. Width matches domain.listing_identity.SYMBOL_MAX_LENGTH (20).';
