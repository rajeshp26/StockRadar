


SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;


CREATE SCHEMA IF NOT EXISTS "public";


ALTER SCHEMA "public" OWNER TO "pg_database_owner";


COMMENT ON SCHEMA "public" IS 'standard public schema';



CREATE OR REPLACE FUNCTION "public"."cdr_ratio_must_be_registered"() RETURNS "trigger"
    LANGUAGE "plpgsql"
    AS $$
BEGIN
    IF NEW.cdr_ratio IS NOT NULL
       AND NOT EXISTS (
           SELECT 1 FROM cdr_ratio_registry r WHERE r.cdr_ratio = NEW.cdr_ratio
       )
    THEN
        RAISE EXCEPTION
            'cdr_ratio % for company_id=% is not a registered structural ratio; add it to cdr_ratio_registry with its meaning if it is genuinely structural',
            NEW.cdr_ratio,
            NEW.company_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;


ALTER FUNCTION "public"."cdr_ratio_must_be_registered"() OWNER TO "postgres";


COMMENT ON FUNCTION "public"."cdr_ratio_must_be_registered"() IS 'Rejects any companies.cdr_ratio absent from cdr_ratio_registry. Installed by 010 because 009''s range constraint could not distinguish a legitimate structural ratio from a market-derived one that merely looked plausible.';



CREATE OR REPLACE FUNCTION "public"."checkpoint_cannot_predate_capture"() RETURNS "trigger"
    LANGUAGE "plpgsql"
    AS $$
DECLARE
    is_projection BOOLEAN;
    effective    DATE;
    captured     DATE;
BEGIN
    is_projection := NEW.event_type = 'position_state_checkpoint'
                     OR NEW.metadata->>'source' = 'portfolio_holdings';

    -- IS NOT TRUE, not "NOT is_projection". When metadata carries no source the
    -- comparison yields NULL, not FALSE, and NOT NULL is still NULL -- which IF
    -- treats as untaken, so the early return would be skipped and genuine
    -- historical imports would be rejected. It also covers metadata IS NULL.
    IF is_projection IS NOT TRUE THEN
        RETURN NEW;
    END IF;

    IF NEW.data->>'effective_date' IS NULL THEN
        RETURN NEW;
    END IF;

    IF NEW.data->>'effective_date' !~ '^\d{4}-\d{2}-\d{2}' THEN
        RAISE EXCEPTION
            'portfolio_events.data.effective_date must be an ISO date (YYYY-MM-DD), got %',
            NEW.data->>'effective_date'
            USING ERRCODE = 'check_violation';
    END IF;

    effective := left(NEW.data->>'effective_date', 10)::date;
    captured  := (NOW() AT TIME ZONE 'UTC')::date;

    IF effective < captured THEN
        RAISE EXCEPTION
            'State import dated % predates its capture date % (event_type=%). A snapshot of current holdings is only true as of the moment it was captured; backdating it re-applies corporate actions to quantities that already include them. Use the capture date as effective_date, or record real transactions as history preceding a checkpoint.',
            effective, captured, NEW.event_type
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;


ALTER FUNCTION "public"."checkpoint_cannot_predate_capture"() OWNER TO "postgres";


COMMENT ON FUNCTION "public"."checkpoint_cannot_predate_capture"() IS 'Rejects a position_state_checkpoint or portfolio_holdings-sourced event whose data.effective_date predates its capture date. Installed by 013 because EventStore''s write-time guard constrains only callers that import it, and scripts/ hold a raw client that does not.';



CREATE OR REPLACE FUNCTION "public"."event_insert_sequence_trigger"() RETURNS "trigger"
    LANGUAGE "plpgsql"
    AS $$
BEGIN
  INSERT INTO public.event_sequence (event_id, aggregate_id, version, created_at)
  VALUES (NEW.id, NEW.aggregate_id, NEW.event_version, NEW.created_at);
  RETURN NEW;
END;
$$;


ALTER FUNCTION "public"."event_insert_sequence_trigger"() OWNER TO "postgres";


CREATE OR REPLACE FUNCTION "public"."update_updated_at_column"() RETURNS "trigger"
    LANGUAGE "plpgsql"
    AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$;


ALTER FUNCTION "public"."update_updated_at_column"() OWNER TO "postgres";


CREATE OR REPLACE FUNCTION "public"."update_watchlists_updated_at"() RETURNS "trigger"
    LANGUAGE "plpgsql"
    AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$;


ALTER FUNCTION "public"."update_watchlists_updated_at"() OWNER TO "postgres";

SET default_tablespace = '';

SET default_table_access_method = "heap";


CREATE TABLE IF NOT EXISTS "public"."derived_financial_metrics" (
    "metric_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "fiscal_year" integer NOT NULL,
    "period_end_date" "date",
    "roic" numeric(10,6),
    "roe" numeric(10,6),
    "gross_margin" numeric(10,6),
    "operating_margin" numeric(10,6),
    "net_margin" numeric(10,6),
    "fcf_margin" numeric(10,6),
    "free_cash_flow" numeric(20,2),
    "dividend_payout_ratio" numeric(10,6),
    "fcf_dividend_payout_ratio" numeric(10,6),
    "dividend_coverage_fcf" numeric(10,6),
    "computed_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "source_version_tag" "text",
    "data_source" character varying(50) DEFAULT 'derived'::character varying NOT NULL,
    "confidence_score" double precision DEFAULT 1.0 NOT NULL,
    "validation_notes" "text",
    "fcf_conversion" numeric(10,6),
    "debt_to_equity" numeric(10,6),
    "interest_coverage" numeric(10,6)
);


ALTER TABLE "public"."derived_financial_metrics" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."derived_financial_metrics_metric_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."derived_financial_metrics_metric_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."derived_financial_metrics_metric_id_seq" OWNED BY "public"."derived_financial_metrics"."metric_id";



CREATE TABLE IF NOT EXISTS "public"."_deprecated_derived_financial_metrics" (
    "metric_id" bigint DEFAULT "nextval"('"public"."derived_financial_metrics_metric_id_seq"'::"regclass") NOT NULL,
    "company_id" integer NOT NULL,
    "fiscal_year" integer NOT NULL,
    "period_end_date" "date",
    "roic" numeric(10,6),
    "roe" numeric(10,6),
    "gross_margin" numeric(10,6),
    "operating_margin" numeric(10,6),
    "net_margin" numeric(10,6),
    "fcf_margin" numeric(10,6),
    "free_cash_flow" numeric(20,2),
    "dividend_payout_ratio" numeric(10,6),
    "fcf_dividend_payout_ratio" numeric(10,6),
    "dividend_coverage_fcf" numeric(10,6),
    "computed_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "source_version_tag" "text",
    "data_source" character varying(50) DEFAULT 'derived'::character varying NOT NULL,
    "confidence_score" double precision DEFAULT 1.0 NOT NULL,
    "validation_notes" "text",
    "fcf_conversion" numeric(10,6),
    "debt_to_equity" numeric(10,6),
    "interest_coverage" numeric(10,6)
);


ALTER TABLE "public"."_deprecated_derived_financial_metrics" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."accounts" (
    "id" integer NOT NULL,
    "user_id" integer NOT NULL,
    "account_name" character varying(100) NOT NULL,
    "account_type" character varying(50) NOT NULL,
    "currency" character varying(3) DEFAULT 'USD'::character varying NOT NULL,
    "is_active" boolean DEFAULT true NOT NULL,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."accounts" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."accounts_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."accounts_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."accounts_id_seq" OWNED BY "public"."accounts"."id";



CREATE TABLE IF NOT EXISTS "public"."aggregation_state" (
    "aggregation_id" "text" DEFAULT 'sector_metric_agg'::"text" NOT NULL,
    "is_running" boolean DEFAULT false NOT NULL,
    "last_started_at" timestamp with time zone,
    "last_completed_at" timestamp with time zone,
    "lock_owner" "text",
    "lock_expires_at" timestamp with time zone
);


ALTER TABLE "public"."aggregation_state" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."analysis_history" (
    "history_id" bigint NOT NULL,
    "company_id" bigint,
    "audit_data" "jsonb" NOT NULL,
    "moat_rating" "text",
    "moat_score" integer,
    "intrinsic_value" numeric,
    "created_at" timestamp with time zone DEFAULT "now"()
);


ALTER TABLE "public"."analysis_history" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."analyst_eps_estimates" (
    "estimate_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "fiscal_year" integer NOT NULL,
    "estimate_date" "date" NOT NULL,
    "eps_estimate" numeric(12,4) NOT NULL,
    "number_of_analysts" integer,
    "period_type" character varying(20) DEFAULT 'annual'::character varying,
    "provider" character varying(50) DEFAULT 'defeatbeta'::character varying NOT NULL,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


ALTER TABLE "public"."analyst_eps_estimates" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."analyst_eps_estimates_estimate_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."analyst_eps_estimates_estimate_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."analyst_eps_estimates_estimate_id_seq" OWNED BY "public"."analyst_eps_estimates"."estimate_id";



CREATE TABLE IF NOT EXISTS "public"."balance_sheets" (
    "bs_id" integer NOT NULL,
    "company_id" integer NOT NULL,
    "fiscal_year" integer NOT NULL,
    "fiscal_quarter" smallint,
    "period_end_date" "date" NOT NULL,
    "total_assets" numeric(15,2),
    "current_assets" numeric(15,2),
    "cash_and_cash_equivalents" numeric(15,2),
    "accounts_receivable" numeric(15,2),
    "inventory" numeric(15,2),
    "property_plant_equipment_net" numeric(15,2),
    "intangible_assets" numeric(15,2),
    "goodwill" numeric(15,2),
    "total_liabilities" numeric(15,2),
    "current_liabilities" numeric(15,2),
    "accounts_payable" numeric(15,2),
    "short_term_debt" numeric(15,2),
    "long_term_debt" numeric(15,2),
    "total_debt" numeric(15,2),
    "shareholders_equity" numeric(15,2),
    "retained_earnings" numeric(15,2),
    "common_stock" numeric(15,2),
    "currency" character varying(3),
    "data_source" character varying(50),
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "long_term_investments" numeric(15,2),
    "other_non_current_assets" numeric(15,2),
    "other_current_liabilities" numeric(15,2),
    "minority_interest" numeric(15,2),
    "total_liabilities_and_equity" numeric(15,2),
    "confidence_score" double precision DEFAULT 1.0 NOT NULL,
    "last_validated_at" timestamp with time zone,
    "validation_notes" "text",
    "shares_outstanding" bigint,
    "invested_capital" numeric(15,2),
    "capital_lease_obligations" numeric(15,2),
    "total_non_current_liabilities" numeric(15,2),
    "total_non_current_assets" numeric(15,2),
    "tangible_book_value" numeric(15,2),
    "deferred_revenue_current" numeric(15,2),
    "deferred_revenue_non_current" numeric(15,2),
    "other_current_assets" numeric(15,2),
    "field_sources" "jsonb",
    CONSTRAINT "check_balance_confidence" CHECK ((("confidence_score" >= (0.0)::double precision) AND ("confidence_score" <= (1.0)::double precision))),
    CONSTRAINT "check_balance_data_source" CHECK ((("data_source")::"text" = ANY ((ARRAY['defeat_beta'::character varying, 'defeatbeta'::character varying, 'yfinance'::character varying, 'yfinance_backfill'::character varying, 'manual'::character varying, 'external_api'::character varying, 'stockdex'::character varying, 'edgar'::character varying, 'derived'::character varying])::"text"[]))),
    CONSTRAINT "check_fiscal_quarter_bs" CHECK ((("fiscal_quarter" IS NULL) OR (("fiscal_quarter" >= 1) AND ("fiscal_quarter" <= 4))))
);


ALTER TABLE "public"."balance_sheets" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."balance_sheets_bs_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."balance_sheets_bs_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."balance_sheets_bs_id_seq" OWNED BY "public"."balance_sheets"."bs_id";



CREATE TABLE IF NOT EXISTS "public"."benchmark_config" (
    "role" character varying NOT NULL,
    "company_id" integer NOT NULL,
    "symbol" character varying NOT NULL,
    "market" character varying DEFAULT 'US'::character varying NOT NULL,
    "description" "text",
    "is_active" boolean DEFAULT true NOT NULL,
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."benchmark_config" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."benchmark_series" (
    "id" bigint NOT NULL,
    "account_key" "text" NOT NULL,
    "symbol" "text" NOT NULL,
    "series_date" "date" NOT NULL,
    "value" numeric(18,4) NOT NULL,
    "inception_date" "date" NOT NULL,
    "initial_value" numeric(18,4) NOT NULL,
    "fingerprint" "text" NOT NULL,
    "computed_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "last_mark_date" "date" NOT NULL
);


ALTER TABLE "public"."benchmark_series" OWNER TO "postgres";


COMMENT ON TABLE "public"."benchmark_series" IS 'Materialised same-cash-flows benchmark series; one row per (account set, symbol, date). Sliced by period on read, rebuilt only when the input fingerprint changes.';



COMMENT ON COLUMN "public"."benchmark_series"."account_key" IS 'Sorted comma-joined account ids (portfolio path) or ''holding:<SYMBOL>'' (holding path).';



COMMENT ON COLUMN "public"."benchmark_series"."fingerprint" IS 'SHA-256(32) over account_key, symbol, inception, seed, ordered cash flows and price-row count. Mismatch => rebuild, never serve.';



COMMENT ON COLUMN "public"."benchmark_series"."last_mark_date" IS 'Latest date covered by this build; earlier rows are frozen and only the tail is recomputed next run.';



CREATE SEQUENCE IF NOT EXISTS "public"."benchmark_series_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."benchmark_series_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."benchmark_series_id_seq" OWNED BY "public"."benchmark_series"."id";



CREATE SEQUENCE IF NOT EXISTS "public"."business_moat_analysis_moat_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."business_moat_analysis_moat_id_seq" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."business_moat_analysis" (
    "moat_id" integer DEFAULT "nextval"('"public"."business_moat_analysis_moat_id_seq"'::"regclass") NOT NULL,
    "company_id" integer NOT NULL,
    "moat_score" integer,
    "moat_rating" character varying(20),
    "moat_description" "text",
    "data_payload" "jsonb",
    "analysis_date" "date" DEFAULT CURRENT_DATE NOT NULL,
    "calculated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."business_moat_analysis" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."cash_flow_statements" (
    "cf_id" integer NOT NULL,
    "company_id" integer NOT NULL,
    "fiscal_year" integer NOT NULL,
    "fiscal_quarter" smallint,
    "period_end_date" "date" NOT NULL,
    "cash_from_operating_activities" numeric(15,2),
    "net_income" numeric(15,2),
    "depreciation_amortization" numeric(15,2),
    "change_in_working_capital" numeric(15,2),
    "deferred_taxes" numeric(15,2),
    "stock_based_compensation" numeric(15,2),
    "capital_expenditures" numeric(15,2),
    "acquisitions" numeric(15,2),
    "asset_sales" numeric(15,2),
    "investment_purchases" numeric(15,2),
    "debt_issued" numeric(15,2),
    "debt_repayment" numeric(15,2),
    "dividends_paid" numeric(15,2),
    "share_repurchases" numeric(15,2),
    "share_issuance" numeric(15,2),
    "currency" character varying(3),
    "data_source" character varying(50),
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "cash_from_investing_activities" numeric(15,2),
    "cash_from_financing_activities" numeric(15,2),
    "confidence_score" double precision DEFAULT 1.0 NOT NULL,
    "last_validated_at" timestamp with time zone,
    "validation_notes" "text",
    "net_change_in_cash" numeric(15,2),
    "effect_of_fx_on_cash" numeric(15,2),
    "beginning_cash" numeric(15,2),
    "ending_cash" numeric(15,2),
    "short_term_debt_net_change" numeric(15,2),
    "asset_impairment_charge" numeric(15,2),
    "free_cash_flow" numeric(15,2),
    "field_sources" "jsonb",
    CONSTRAINT "check_cashflow_confidence" CHECK ((("confidence_score" >= (0.0)::double precision) AND ("confidence_score" <= (1.0)::double precision))),
    CONSTRAINT "check_cashflow_data_source" CHECK ((("data_source")::"text" = ANY ((ARRAY['defeat_beta'::character varying, 'defeatbeta'::character varying, 'yfinance'::character varying, 'yfinance_backfill'::character varying, 'manual'::character varying, 'external_api'::character varying, 'stockdex'::character varying, 'edgar'::character varying, 'derived'::character varying])::"text"[]))),
    CONSTRAINT "check_fiscal_quarter_cf" CHECK ((("fiscal_quarter" IS NULL) OR (("fiscal_quarter" >= 1) AND ("fiscal_quarter" <= 4))))
);


ALTER TABLE "public"."cash_flow_statements" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."cash_flow_statements_cf_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."cash_flow_statements_cf_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."cash_flow_statements_cf_id_seq" OWNED BY "public"."cash_flow_statements"."cf_id";



CREATE TABLE IF NOT EXISTS "public"."cdr_ratio_registry" (
    "cdr_ratio" numeric(10,2) NOT NULL,
    "meaning" "text" NOT NULL
);


ALTER TABLE "public"."cdr_ratio_registry" OWNER TO "postgres";


COMMENT ON TABLE "public"."cdr_ratio_registry" IS 'Authoritative allowlist of structural CDR ratios (1 CDR = 1/cdr_ratio of the underlying US share). A cdr_ratio is structural, fixed by the depositary at issuance, and is never a market measurement. Adding a row here is the supported way to express a newly encountered depositary ratio; nothing in the pricing path may insert one.';



CREATE TABLE IF NOT EXISTS "public"."companies" (
    "company_id" integer NOT NULL,
    "ticker_symbol" character varying(10) NOT NULL,
    "company_name" character varying(255) NOT NULL,
    "exchange" character varying(50) DEFAULT 'UNKNOWN'::character varying NOT NULL,
    "sector" character varying(100),
    "industry" character varying(100),
    "currency" character varying(3) DEFAULT 'USD'::character varying NOT NULL,
    "fiscal_year_end_month" integer,
    "description" "text",
    "website" character varying(255),
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "next_earnings_date" "date",
    "first_financial_data_loaded_at" timestamp with time zone,
    "last_financial_refresh_at" timestamp with time zone,
    "last_refreshed_fiscal_year" integer,
    "last_refreshed_fiscal_quarter" smallint,
    "data_completeness_status" character varying(50) DEFAULT 'INITIAL'::character varying NOT NULL,
    "security_type" character varying DEFAULT 'stock'::character varying NOT NULL,
    "last_price_refresh_at" timestamp with time zone,
    "last_price_attempt_at" timestamp with time zone,
    "last_price_success_at" timestamp with time zone,
    "consecutive_price_failures" integer DEFAULT 0,
    "cdr_ratio" numeric(10,2) DEFAULT NULL::numeric,
    "cdr_ratio_date" "date",
    "cdr_ratio_source" "text",
    CONSTRAINT "check_completeness_status" CHECK ((("data_completeness_status")::"text" = ANY ((ARRAY['INITIAL'::character varying, 'PARTIAL'::character varying, 'COMPLETE'::character varying, 'CURRENT'::character varying])::"text"[]))),
    CONSTRAINT "check_fiscal_quarter" CHECK ((("last_refreshed_fiscal_quarter" IS NULL) OR (("last_refreshed_fiscal_quarter" >= 1) AND ("last_refreshed_fiscal_quarter" <= 4)))),
    CONSTRAINT "companies_cdr_ratio_range" CHECK ((("cdr_ratio" IS NULL) OR (("cdr_ratio" > (0)::numeric) AND ("cdr_ratio" <= (1000)::numeric) AND ("cdr_ratio_source" IS NOT NULL) AND ("cdr_ratio_source" = 'structural_constant'::"text"))))
);


ALTER TABLE "public"."companies" OWNER TO "postgres";


COMMENT ON COLUMN "public"."companies"."cdr_ratio" IS 'Structural CDR ratio (1 CDR = 1/cdr_ratio of the underlying US share), fixed at issuance by the depositary. NOT a market measurement - never derived from price or cost data. NULL for companies that are not CDRs.';



COMMENT ON COLUMN "public"."companies"."cdr_ratio_source" IS 'Provenance of cdr_ratio. Only ''structural_constant'' is a legitimate value.';



CREATE SEQUENCE IF NOT EXISTS "public"."companies_company_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."companies_company_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."companies_company_id_seq" OWNED BY "public"."companies"."company_id";



CREATE TABLE IF NOT EXISTS "public"."company_refresh_requests" (
    "company_id" integer NOT NULL,
    "requested_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "scopes" "text"[] NOT NULL,
    "reasons" "text"[] NOT NULL,
    "priority" integer DEFAULT 50,
    "processed" boolean DEFAULT false
);


ALTER TABLE "public"."company_refresh_requests" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."company_summary" (
    "summary_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "snapshot_date" "date" DEFAULT CURRENT_DATE NOT NULL,
    "market_cap" numeric(20,2),
    "enterprise_value" numeric(20,2),
    "shares_outstanding" numeric(20,2),
    "implied_shares_outstanding" numeric(20,2),
    "beta" numeric(8,4),
    "trailing_pe" numeric(10,4),
    "forward_pe" numeric(10,4),
    "trailing_eps" numeric(10,4),
    "forward_eps" numeric(10,4),
    "enterprise_to_ebitda" numeric(10,4),
    "enterprise_to_revenue" numeric(10,4),
    "peg_ratio" numeric(10,4),
    "currency" character varying(5) DEFAULT 'USD'::character varying,
    "provider" character varying(50) DEFAULT 'defeatbeta'::character varying,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."company_summary" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."company_summary_summary_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."company_summary_summary_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."company_summary_summary_id_seq" OWNED BY "public"."company_summary"."summary_id";



CREATE TABLE IF NOT EXISTS "public"."company_valuation_overrides" (
    "company_id" integer NOT NULL,
    "method" character varying(40) NOT NULL,
    "params" "jsonb" NOT NULL,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT "company_valuation_overrides_method_check" CHECK ((("method")::"text" = ANY ((ARRAY['rule1'::character varying, 'ddm_gordon'::character varying, 'ddm_two_stage'::character varying, 'dcf'::character varying, 'owner_earnings'::character varying, 'relative'::character varying, 'canslim'::character varying, 'residual_income'::character varying, 'magic_formula'::character varying])::"text"[])))
);


ALTER TABLE "public"."company_valuation_overrides" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."currencies" (
    "code" character varying(3) NOT NULL,
    "name" character varying(50) NOT NULL,
    "symbol" character varying(5)
);


ALTER TABLE "public"."currencies" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."current_market_data" (
    "company_id" integer NOT NULL,
    "current_price" numeric(10,4) NOT NULL,
    "open_price" numeric(10,4),
    "high_price" numeric(10,4),
    "low_price" numeric(10,4),
    "close_price" numeric(10,4),
    "volume" bigint,
    "market_state" character varying(20),
    "last_updated" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "source" "text" DEFAULT 'yfinance'::"text"
);


ALTER TABLE "public"."current_market_data" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."data_conflicts" (
    "conflict_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "fiscal_year" integer NOT NULL,
    "fiscal_quarter" smallint,
    "field_name" character varying(100) NOT NULL,
    "existing_value" numeric,
    "existing_source" character varying(50) NOT NULL,
    "new_value" numeric,
    "new_source" character varying(50) NOT NULL,
    "percent_diff" double precision NOT NULL,
    "resolved" boolean DEFAULT false,
    "resolution_notes" "text",
    "resolution_choice" character varying(50),
    "detected_at" timestamp with time zone NOT NULL,
    "resolved_at" timestamp with time zone,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT "check_conflict_values" CHECK (((("existing_value" IS NOT NULL) OR ("new_value" IS NOT NULL)) AND ("percent_diff" >= (0)::double precision))),
    CONSTRAINT "check_resolution_choice" CHECK ((("resolution_choice" IS NULL) OR (("resolution_choice")::"text" = ANY ((ARRAY['keep_existing'::character varying, 'use_new'::character varying, 'manual_review'::character varying])::"text"[]))))
);


ALTER TABLE "public"."data_conflicts" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."data_conflicts_conflict_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."data_conflicts_conflict_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."data_conflicts_conflict_id_seq" OWNED BY "public"."data_conflicts"."conflict_id";



CREATE TABLE IF NOT EXISTS "public"."data_quality_events" (
    "event_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "scope" character varying(40) NOT NULL,
    "metric" character varying(60) NOT NULL,
    "severity" character varying(10) NOT NULL,
    "message" "text" NOT NULL,
    "details" "jsonb",
    "detected_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


ALTER TABLE "public"."data_quality_events" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."data_quality_events_event_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."data_quality_events_event_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."data_quality_events_event_id_seq" OWNED BY "public"."data_quality_events"."event_id";



CREATE TABLE IF NOT EXISTS "public"."dcf_valuations" (
    "dcf_id" integer NOT NULL,
    "company_id" integer NOT NULL,
    "analysis_date" "date",
    "forecast_years" integer,
    "revenue_growth_rate" numeric(5,2),
    "terminal_growth_rate" numeric(5,2),
    "wacc_used" numeric(5,3),
    "fcf_margin_assumption" numeric(5,2),
    "total_pv_fcf" numeric(15,2),
    "terminal_value" numeric(15,2),
    "pv_terminal_value" numeric(15,2),
    "enterprise_value_dcf" numeric(15,2),
    "less_net_debt" numeric(15,2),
    "equity_value" numeric(15,2),
    "shares_outstanding" bigint,
    "intrinsic_value_per_share" numeric(10,2),
    "current_stock_price" numeric(10,2),
    "upside_downside_pct" numeric(6,2),
    "analyst_name" character varying(100),
    "sensitivity_scenarios" "jsonb",
    "notes" "text",
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."dcf_valuations" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."dcf_valuations_dcf_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."dcf_valuations_dcf_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."dcf_valuations_dcf_id_seq" OWNED BY "public"."dcf_valuations"."dcf_id";



CREATE TABLE IF NOT EXISTS "public"."ddm_valuations" (
    "ddm_id" integer NOT NULL,
    "company_id" integer NOT NULL,
    "analysis_date" "date",
    "current_dps" numeric(10,4),
    "next_year_dps" numeric(10,4),
    "dividend_growth_rate" numeric(5,2),
    "required_return" numeric(5,3),
    "intrinsic_value_gordon" numeric(10,2),
    "high_growth_years" integer,
    "high_growth_rate" numeric(5,2),
    "stable_growth_rate" numeric(5,2),
    "intrinsic_value_multistage" numeric(10,2),
    "current_stock_price" numeric(10,2),
    "upside_downside_pct" numeric(6,2),
    "analyst_name" character varying(100),
    "notes" "text",
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."ddm_valuations" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."ddm_valuations_ddm_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."ddm_valuations_ddm_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."ddm_valuations_ddm_id_seq" OWNED BY "public"."ddm_valuations"."ddm_id";



CREATE TABLE IF NOT EXISTS "public"."dividend_history" (
    "dividend_id" integer NOT NULL,
    "company_id" integer NOT NULL,
    "ex_dividend_date" "date" NOT NULL,
    "payment_date" "date",
    "record_date" "date",
    "dividend_amount" numeric(10,4),
    "dividend_type" character varying(30) DEFAULT 'regular'::character varying,
    "currency" character(3) DEFAULT 'USD'::"bpchar",
    "frequency" character varying(20),
    "data_source" character varying(50),
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "confidence_score" double precision DEFAULT 1.0 NOT NULL,
    "last_validated_at" timestamp with time zone,
    "validation_notes" "text",
    CONSTRAINT "check_dividend_confidence" CHECK ((("confidence_score" >= (0.0)::double precision) AND ("confidence_score" <= (1.0)::double precision))),
    CONSTRAINT "check_dividend_data_source" CHECK ((("data_source")::"text" = ANY ((ARRAY['defeat_beta'::character varying, 'defeatbeta'::character varying, 'yfinance'::character varying, 'yfinance_backfill'::character varying, 'manual'::character varying, 'external_api'::character varying, 'stockdex'::character varying, 'edgar'::character varying, 'derived'::character varying])::"text"[])))
);


ALTER TABLE "public"."dividend_history" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."dividend_history_dividend_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."dividend_history_dividend_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."dividend_history_dividend_id_seq" OWNED BY "public"."dividend_history"."dividend_id";



CREATE TABLE IF NOT EXISTS "public"."dividend_metrics" (
    "metric_id" integer NOT NULL,
    "company_id" integer,
    "fiscal_year" integer,
    "annual_dps" numeric(10,4),
    "dividend_yield" numeric(5,2),
    "dividend_growth_rate_3yr" numeric(5,2),
    "dividend_growth_rate_5yr" numeric(5,2),
    "dividend_growth_rate_10yr" numeric(5,2),
    "consecutive_years_paid" integer,
    "fcfe_coverage_ratio" numeric(5,2),
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "cash_dividend_payout_ratio" numeric(10,2),
    "ebitda_dividend_coverage" numeric(10,2),
    "retention_ratio" numeric(10,2)
);


ALTER TABLE "public"."dividend_metrics" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."dividend_metrics_metric_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."dividend_metrics_metric_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."dividend_metrics_metric_id_seq" OWNED BY "public"."dividend_metrics"."metric_id";



CREATE SEQUENCE IF NOT EXISTS "public"."dividend_safety_analysis_safety_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."dividend_safety_analysis_safety_id_seq" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."dividend_safety_analysis" (
    "safety_id" integer DEFAULT "nextval"('"public"."dividend_safety_analysis_safety_id_seq"'::"regclass") NOT NULL,
    "company_id" integer,
    "analysis_date" "date" DEFAULT CURRENT_DATE,
    "fiscal_year" integer,
    "eps_payout_ratio" numeric(10,2),
    "eps_payout_rating" character varying(20),
    "cash_payout_ratio" numeric(10,2),
    "cash_payout_rating" character varying(20),
    "fcf_payout_ratio" numeric(10,2),
    "fcf_payout_rating" character varying(20),
    "fcf_dividend_coverage" numeric(10,2),
    "fcf_coverage_rating" character varying(20),
    "ebitda_dividend_coverage" numeric(10,2),
    "ebitda_coverage_rating" character varying(20),
    "interest_coverage" numeric(10,2),
    "interest_coverage_rating" character varying(20),
    "net_debt_to_ebitda" numeric(10,2),
    "leverage_rating" character varying(20),
    "consecutive_dividend_years" integer,
    "dividend_growth_10yr" numeric(10,2),
    "retention_ratio" numeric(10,2),
    "sustainability_rating" character varying(20),
    "overall_safety_score" numeric(3,1),
    "overall_safety_rating" character varying(20),
    "analyst_name" character varying(100),
    "notes" "text",
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."dividend_safety_analysis" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."earnings" (
    "earnings_id" integer NOT NULL,
    "company_id" integer NOT NULL,
    "fiscal_year" integer NOT NULL,
    "fiscal_quarter" smallint,
    "period_end_date" "date" NOT NULL,
    "announcement_date" "date",
    "eps_reported_basic" numeric(10,4),
    "eps_reported_diluted" numeric(10,4),
    "eps_estimate" numeric(10,4),
    "eps_surprise_amount" numeric(10,4),
    "eps_surprise_percent" numeric(8,3),
    "revenue_reported" numeric(18,2),
    "revenue_estimate" numeric(18,2),
    "revenue_surprise_amount" numeric(18,2),
    "revenue_surprise_percent" numeric(8,3),
    "shares_outstanding_basic" bigint,
    "shares_outstanding_diluted" bigint,
    "currency" character(3),
    "data_source" character varying(50),
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "confidence_score" double precision DEFAULT 1.0 NOT NULL,
    "last_validated_at" timestamp with time zone,
    "validation_notes" "text",
    CONSTRAINT "check_earnings_confidence" CHECK ((("confidence_score" >= (0.0)::double precision) AND ("confidence_score" <= (1.0)::double precision))),
    CONSTRAINT "check_earnings_data_source" CHECK ((("data_source")::"text" = ANY ((ARRAY['defeat_beta'::character varying, 'defeatbeta'::character varying, 'yfinance'::character varying, 'yfinance_backfill'::character varying, 'manual'::character varying, 'external_api'::character varying, 'stockdex'::character varying, 'edgar'::character varying, 'derived'::character varying])::"text"[]))),
    CONSTRAINT "earnings_fiscal_quarter_check" CHECK (((("fiscal_quarter" >= 1) AND ("fiscal_quarter" <= 4)) OR ("fiscal_quarter" IS NULL)))
);


ALTER TABLE "public"."earnings" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."earnings_earnings_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."earnings_earnings_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."earnings_earnings_id_seq" OWNED BY "public"."earnings"."earnings_id";



CREATE TABLE IF NOT EXISTS "public"."earnings_forecast" (
    "earnings_forecast_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "report_date" "date" NOT NULL,
    "period_type" character varying(20) NOT NULL,
    "currency" character varying(5) DEFAULT 'USD'::character varying,
    "estimate_eps_growth" numeric(8,4),
    "estimate_avg_eps" numeric(10,4),
    "estimate_high_eps" numeric(10,4),
    "estimate_low_eps" numeric(10,4),
    "number_of_analysts" integer,
    "thirty_days_ago_estimate_avg_eps" numeric(10,4),
    "sixty_days_ago_estimate_avg_eps" numeric(10,4),
    "ninety_days_ago_estimate_avg_eps" numeric(10,4),
    "year_ago_estimate_avg_eps" numeric(10,4),
    "provider" character varying(50) DEFAULT 'defeatbeta'::character varying,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."earnings_forecast" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."event_sequence" (
    "seq_id" bigint NOT NULL,
    "event_id" "uuid" NOT NULL,
    "aggregate_id" "text" NOT NULL,
    "version" integer NOT NULL,
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."event_sequence" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."event_sequence_seq_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."event_sequence_seq_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."event_sequence_seq_id_seq" OWNED BY "public"."event_sequence"."seq_id";



CREATE TABLE IF NOT EXISTS "public"."exchange_rates" (
    "id" bigint NOT NULL,
    "base_currency" character(3) NOT NULL,
    "target_currency" character(3) NOT NULL,
    "rate" numeric(18,8) NOT NULL,
    "rate_date" "date" NOT NULL,
    "source" "text" DEFAULT 'yfinance'::"text" NOT NULL,
    "fetched_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    CONSTRAINT "currencies_len" CHECK ((("length"("base_currency") = 3) AND ("length"("target_currency") = 3))),
    CONSTRAINT "currencies_uppercase" CHECK (((("base_currency")::"text" = "upper"(("base_currency")::"text")) AND (("target_currency")::"text" = "upper"(("target_currency")::"text")))),
    CONSTRAINT "no_same_currency" CHECK (("base_currency" <> "target_currency")),
    CONSTRAINT "rate_positive" CHECK (("rate" > (0)::numeric))
);


ALTER TABLE "public"."exchange_rates" OWNER TO "postgres";


ALTER TABLE "public"."exchange_rates" ALTER COLUMN "id" ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME "public"."exchange_rates_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);



CREATE SEQUENCE IF NOT EXISTS "public"."financial_health_analysis_health_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."financial_health_analysis_health_id_seq" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."financial_health_analysis" (
    "health_id" integer DEFAULT "nextval"('"public"."financial_health_analysis_health_id_seq"'::"regclass") NOT NULL,
    "company_id" integer,
    "analysis_date" "date" DEFAULT CURRENT_DATE,
    "fiscal_year" integer,
    "overall_health_rating" character varying(20),
    "overall_health_score" numeric(5,2),
    "altman_z_score" numeric(10,2),
    "altman_z_interpretation" character varying(50),
    "piotroski_f_score" integer,
    "piotroski_f_interpretation" character varying(50),
    "ohlson_o_score" character varying(100),
    "debt_to_equity" numeric(10,2),
    "current_ratio" numeric(10,2),
    "quick_ratio" numeric(10,2),
    "interest_coverage" numeric(10,2),
    "fcf_to_debt" numeric(10,2),
    "net_debt_to_ebitda" numeric(10,2),
    "cash_flow_to_debt" numeric(10,2),
    "earnings_quality" numeric(10,2),
    "narrative_resilience" "text",
    "strengths" "jsonb",
    "weaknesses" "jsonb",
    "red_flags" "jsonb",
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."financial_health_analysis" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."financial_ratios" (
    "ratio_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "fiscal_year" integer NOT NULL,
    "period_end_date" "date",
    "roic" numeric(10,6),
    "roe" numeric(10,6),
    "roa" numeric(10,6),
    "gross_margin" numeric(10,6),
    "operating_margin" numeric(10,6),
    "ebitda_margin" numeric(10,6),
    "net_margin" numeric(10,6),
    "fcf_margin" numeric(10,6),
    "free_cash_flow" numeric(20,2),
    "fcf_conversion" numeric(10,6),
    "dividend_payout_ratio" numeric(10,6),
    "fcf_dividend_payout_ratio" numeric(10,6),
    "dividend_coverage_fcf" numeric(10,6),
    "debt_to_equity" numeric(10,6),
    "debt_to_assets" numeric(10,6),
    "long_term_debt_to_equity" numeric(10,6),
    "long_term_debt_to_assets" numeric(10,6),
    "interest_coverage" numeric(10,6),
    "current_ratio" numeric(10,6),
    "quick_ratio" numeric(10,6),
    "asset_turnover" numeric(10,6),
    "inventory_turnover" numeric(10,6),
    "revenue_per_share" numeric(14,4),
    "ocf_per_share" numeric(14,4),
    "fcf_per_share" numeric(14,4),
    "ebit_per_share" numeric(14,4),
    "ebitda_per_share" numeric(14,4),
    "book_value_per_share" numeric(14,4),
    "tangible_book_value_per_share" numeric(14,4),
    "cash_per_share" numeric(14,4),
    "total_debt_per_share" numeric(14,4),
    "working_capital_per_share" numeric(14,4),
    "capex_per_share" numeric(14,4),
    "computed_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "source_version_tag" "text",
    "data_source" character varying(50) DEFAULT 'derived'::character varying NOT NULL,
    "confidence_score" double precision DEFAULT 1.0 NOT NULL,
    "validation_notes" "text",
    "fiscal_quarter" smallint,
    "piotroski_score" double precision,
    "altman_z_score" double precision,
    "trailing_pe" numeric(10,4),
    "quarter_end_price" numeric(12,4),
    "market_cap" numeric(20,2),
    "enterprise_value" numeric(20,2),
    "ev_ebitda" numeric(20,4),
    "price_to_fcf" numeric(20,4)
);


ALTER TABLE "public"."financial_ratios" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."financial_ratios_ratio_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."financial_ratios_ratio_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."financial_ratios_ratio_id_seq" OWNED BY "public"."financial_ratios"."ratio_id";



CREATE TABLE IF NOT EXISTS "public"."freshness_snapshot" (
    "id" bigint NOT NULL,
    "domain" "text" NOT NULL,
    "as_of" "date" NOT NULL,
    "expected_period" "text" NOT NULL,
    "total" integer NOT NULL,
    "covered" integer NOT NULL,
    "pct" numeric(5,2) NOT NULL,
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."freshness_snapshot" OWNER TO "postgres";


COMMENT ON TABLE "public"."freshness_snapshot" IS 'Daily per-domain data freshness coverage snapshots.';



COMMENT ON COLUMN "public"."freshness_snapshot"."pct" IS 'Coverage as percentage (0.00-100.00); below threshold alerts.';



CREATE SEQUENCE IF NOT EXISTS "public"."freshness_snapshot_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."freshness_snapshot_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."freshness_snapshot_id_seq" OWNED BY "public"."freshness_snapshot"."id";



CREATE TABLE IF NOT EXISTS "public"."fx_rate_history" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "from_currency" "text" NOT NULL,
    "to_currency" "text" NOT NULL,
    "rate_date" "date" NOT NULL,
    "rate" numeric(20,10) NOT NULL,
    "source" "text" DEFAULT 'yfinance'::"text",
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."fx_rate_history" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."group_metric_stats" (
    "id" integer NOT NULL,
    "group_type" "text" NOT NULL,
    "group_key" "text" NOT NULL,
    "metric_id" "text" NOT NULL,
    "p05" numeric(10,2),
    "p25" numeric(10,2),
    "p50" numeric(10,2),
    "p75" numeric(10,2),
    "p95" numeric(10,2),
    "mean" numeric(10,2),
    "sample_size" integer DEFAULT 0 NOT NULL,
    "computed_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."group_metric_stats" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."group_metric_stats_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."group_metric_stats_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."group_metric_stats_id_seq" OWNED BY "public"."group_metric_stats"."id";



CREATE TABLE IF NOT EXISTS "public"."income_statements" (
    "is_id" integer NOT NULL,
    "company_id" integer NOT NULL,
    "fiscal_year" integer NOT NULL,
    "fiscal_quarter" smallint,
    "period_end_date" "date" NOT NULL,
    "revenue" numeric(15,2),
    "cost_of_goods_sold" numeric(15,2),
    "gross_profit" numeric(15,2),
    "operating_expenses" numeric(15,2),
    "rd_expenses" numeric(15,2),
    "sga_expenses" numeric(15,2),
    "operating_income" numeric(15,2),
    "interest_expense" numeric(15,2),
    "tax_expense" numeric(15,2),
    "net_income" numeric(15,2),
    "ebitda" numeric(15,2),
    "currency" character varying(3),
    "data_source" character varying(50),
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "non_operating_income_expense" numeric(15,2),
    "pretax_income" numeric(15,2),
    "equity_in_earnings" numeric(15,2),
    "minority_interest" numeric(15,2),
    "income_from_continuing_operations" numeric(15,2),
    "discontinued_operations" numeric(15,2),
    "net_income_to_common" numeric(15,2),
    "preferred_dividends" numeric(15,2),
    "ebit" numeric(15,2),
    "confidence_score" double precision DEFAULT 1.0 NOT NULL,
    "last_validated_at" timestamp with time zone,
    "validation_notes" "text",
    "eps_basic" numeric(10,4),
    "eps_diluted" numeric(10,4),
    "shares_outstanding_basic" bigint,
    "shares_outstanding_diluted" bigint,
    "interest_income" numeric(15,2),
    "effective_tax_rate" numeric(8,6),
    "total_unusual_items" numeric(15,2),
    "special_charges" numeric(15,2),
    "field_sources" "jsonb",
    CONSTRAINT "check_is_confidence" CHECK ((("confidence_score" >= (0.0)::double precision) AND ("confidence_score" <= (1.0)::double precision))),
    CONSTRAINT "check_is_data_source" CHECK ((("data_source")::"text" = ANY ((ARRAY['defeat_beta'::character varying, 'defeatbeta'::character varying, 'yfinance'::character varying, 'yfinance_backfill'::character varying, 'manual'::character varying, 'external_api'::character varying, 'stockdex'::character varying, 'edgar'::character varying, 'derived'::character varying])::"text"[]))),
    CONSTRAINT "check_is_fiscal_quarter" CHECK (((("fiscal_quarter" >= 1) AND ("fiscal_quarter" <= 4)) OR ("fiscal_quarter" IS NULL)))
);


ALTER TABLE "public"."income_statements" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."income_statements_is_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."income_statements_is_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."income_statements_is_id_seq" OWNED BY "public"."income_statements"."is_id";



CREATE TABLE IF NOT EXISTS "public"."industry_multiples" (
    "industry_multiple_id" integer NOT NULL,
    "sector" character varying(100),
    "industry" character varying(100),
    "calculation_date" "date",
    "avg_pe" numeric(10,2),
    "avg_pb" numeric(10,2),
    "avg_ps" numeric(10,2),
    "avg_pcf" numeric(10,2),
    "avg_peg" numeric(10,2),
    "avg_ev_ebitda" numeric(10,2),
    "avg_ev_revenue" numeric(10,2),
    "avg_ev_fcf" numeric(10,2),
    "median_pe" numeric(10,2),
    "median_pb" numeric(10,2),
    "median_ps" numeric(10,2),
    "median_ev_ebitda" numeric(10,2),
    "median_ev_revenue" numeric(10,2),
    "avg_eps_growth" numeric(5,2),
    "median_eps_growth" numeric(5,2),
    "avg_revenue_growth" numeric(5,2),
    "sample_size" integer,
    "data_source" character varying(50),
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "avg_roic" numeric(10,2),
    "avg_gross_margin" numeric(10,2)
);


ALTER TABLE "public"."industry_multiples" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."industry_multiples_industry_multiple_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."industry_multiples_industry_multiple_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."industry_multiples_industry_multiple_id_seq" OWNED BY "public"."industry_multiples"."industry_multiple_id";



CREATE TABLE IF NOT EXISTS "public"."institutional_holdings" (
    "holding_id" bigint NOT NULL,
    "investor_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "quarter_end_date" "date" NOT NULL,
    "filing_date" "date" NOT NULL,
    "shares_held" bigint NOT NULL,
    "position_value" numeric NOT NULL,
    "portfolio_weight" numeric,
    "shares_change" bigint,
    "shares_change_pct" numeric,
    "change_type" character varying(20),
    "data_source" character varying(50) DEFAULT 'edgar'::character varying,
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."institutional_holdings" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."institutional_holdings_holding_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."institutional_holdings_holding_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."institutional_holdings_holding_id_seq" OWNED BY "public"."institutional_holdings"."holding_id";



CREATE TABLE IF NOT EXISTS "public"."institutional_investors" (
    "investor_id" bigint NOT NULL,
    "cik" character varying(10) NOT NULL,
    "investor_name" character varying(255) NOT NULL,
    "firm_name" character varying(255) NOT NULL,
    "is_super_investor" boolean DEFAULT false,
    "investor_tag" character varying(50),
    "investment_style" character varying(100),
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "last_filed_period" "date",
    "last_filed_date" "date",
    "is_active" boolean DEFAULT true
);


ALTER TABLE "public"."institutional_investors" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."institutional_investors_investor_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."institutional_investors_investor_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."institutional_investors_investor_id_seq" OWNED BY "public"."institutional_investors"."investor_id";



CREATE TABLE IF NOT EXISTS "public"."intrinsic_value_analysis" (
    "analysis_id" integer NOT NULL,
    "company_id" integer,
    "growth_rate" numeric(10,4),
    "current_eps" numeric(15,4),
    "future_pe" numeric(10,2),
    "future_price" numeric(15,2),
    "sticker_price" numeric(15,2),
    "mos_price" numeric(15,2),
    "last_updated" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."intrinsic_value_analysis" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."intrinsic_value_analysis_analysis_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."intrinsic_value_analysis_analysis_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."intrinsic_value_analysis_analysis_id_seq" OWNED BY "public"."intrinsic_value_analysis"."analysis_id";



CREATE TABLE IF NOT EXISTS "public"."job_attempts" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "job_id" "uuid" NOT NULL,
    "attempt" integer NOT NULL,
    "status" "text" NOT NULL,
    "started_at" timestamp with time zone,
    "finished_at" timestamp with time zone,
    "error" "text",
    "duration_ms" integer,
    CONSTRAINT "job_attempts_status_check" CHECK (("status" = ANY (ARRAY['running'::"text", 'succeeded'::"text", 'failed'::"text"])))
);


ALTER TABLE "public"."job_attempts" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."jobs" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "job_type" "text" NOT NULL,
    "resource_type" "text",
    "resource_id" "text",
    "dedupe_key" "text" NOT NULL,
    "priority" integer DEFAULT 50,
    "status" "text" DEFAULT 'pending'::"text" NOT NULL,
    "payload" "jsonb",
    "not_before" timestamp with time zone,
    "available_at" timestamp with time zone DEFAULT "now"(),
    "lease_owner" "text",
    "lease_token" "uuid",
    "leased_until" timestamp with time zone,
    "attempts" integer DEFAULT 0,
    "max_attempts" integer DEFAULT 3,
    "last_error" "text",
    "last_error_at" timestamp with time zone,
    "created_at" timestamp with time zone DEFAULT "now"(),
    "updated_at" timestamp with time zone DEFAULT "now"(),
    CONSTRAINT "jobs_status_check" CHECK (("status" = ANY (ARRAY['pending'::"text", 'running'::"text", 'succeeded'::"text", 'dead_letter'::"text", 'cancelled'::"text"])))
);


ALTER TABLE "public"."jobs" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."moat_ai_narratives" (
    "id" bigint NOT NULL,
    "company_id" bigint NOT NULL,
    "symbol" "text" NOT NULL,
    "model" "text" DEFAULT 'openrouter/default'::"text" NOT NULL,
    "narrative" "text" NOT NULL,
    "summary" "text",
    "quant_snapshot" "jsonb",
    "evidence_count" integer DEFAULT 0 NOT NULL,
    "generated_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "generation_time_ms" integer
);


ALTER TABLE "public"."moat_ai_narratives" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."moat_ai_narratives_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."moat_ai_narratives_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."moat_ai_narratives_id_seq" OWNED BY "public"."moat_ai_narratives"."id";



CREATE TABLE IF NOT EXISTS "public"."moat_analysis" (
    "id" bigint NOT NULL,
    "company_id" bigint NOT NULL,
    "symbol" "text" NOT NULL,
    "roic" double precision,
    "wacc" double precision,
    "roic_minus_wacc" double precision,
    "gross_margin_pct" double precision,
    "operating_margin_pct" double precision,
    "net_margin_pct" double precision,
    "roic_5y_avg" double precision,
    "roic_5y_std" double precision,
    "roic_stability_score" double precision,
    "asset_turnover" double precision,
    "capital_efficiency_score" double precision,
    "moat_score" double precision,
    "moat_category" "text",
    "text_analysis_available" boolean DEFAULT false NOT NULL,
    "keyword_matches_count" integer DEFAULT 0 NOT NULL,
    "sector" "text",
    "sector_adjustment" double precision DEFAULT 0.0,
    "ai_narrative_available" boolean DEFAULT false NOT NULL,
    "fiscal_years_used" integer DEFAULT 0 NOT NULL,
    "data_sources" "text" DEFAULT 'database'::"text" NOT NULL,
    "quarters_used" integer DEFAULT 0 NOT NULL,
    "fallbacks_used" boolean DEFAULT false NOT NULL,
    "computed_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    CONSTRAINT "moat_analysis_moat_category_check" CHECK (("moat_category" = ANY (ARRAY['Wide'::"text", 'Narrow'::"text", 'None'::"text", 'Unknown'::"text"])))
);


ALTER TABLE "public"."moat_analysis" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."moat_analysis_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."moat_analysis_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."moat_analysis_id_seq" OWNED BY "public"."moat_analysis"."id";



CREATE TABLE IF NOT EXISTS "public"."moat_keyword_evidence" (
    "id" bigint NOT NULL,
    "company_id" bigint NOT NULL,
    "symbol" "text" NOT NULL,
    "filing_type" "text" DEFAULT '10-K'::"text" NOT NULL,
    "filing_date" "date",
    "accession_number" "text",
    "section" "text",
    "keyword" "text" NOT NULL,
    "keyword_group" "text" NOT NULL,
    "snippet" "text",
    "relevance_score" double precision DEFAULT 1.0,
    "matched_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."moat_keyword_evidence" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."moat_keyword_evidence_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."moat_keyword_evidence_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."moat_keyword_evidence_id_seq" OWNED BY "public"."moat_keyword_evidence"."id";



CREATE TABLE IF NOT EXISTS "public"."portfolio_accounts" (
    "account_id" bigint NOT NULL,
    "user_id" integer NOT NULL,
    "brokerage_id" integer NOT NULL,
    "account_external_id" character varying(100) NOT NULL,
    "account_name" character varying(100) NOT NULL,
    "account_type" character varying(50) NOT NULL,
    "currency" character varying(3) DEFAULT 'USD'::character varying NOT NULL,
    "is_active" boolean DEFAULT true NOT NULL,
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "last_import_at" timestamp with time zone
);


ALTER TABLE "public"."portfolio_accounts" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_accounts_account_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_accounts_account_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."portfolio_accounts_account_id_seq" OWNED BY "public"."portfolio_accounts"."account_id";



CREATE TABLE IF NOT EXISTS "public"."portfolio_brokerages" (
    "brokerage_id" integer NOT NULL,
    "brokerage_code" character varying(50) NOT NULL,
    "brokerage_name" character varying(100) NOT NULL,
    "country_code" character varying(2) DEFAULT 'CA'::character varying NOT NULL,
    "is_active" boolean DEFAULT true NOT NULL,
    "parser_class" character varying(100),
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "dividend_resolution" character varying(16) DEFAULT 'unknown'::character varying NOT NULL,
    "dividend_resolution_note" "text",
    CONSTRAINT "chk_portfolio_brokerages_dividend_resolution" CHECK ((("dividend_resolution")::"text" = ANY ((ARRAY['daily'::character varying, 'weekly'::character varying, 'monthly'::character varying, 'quarterly'::character varying, 'unknown'::character varying])::"text"[])))
);


ALTER TABLE "public"."portfolio_brokerages" OWNER TO "postgres";


COMMENT ON COLUMN "public"."portfolio_brokerages"."dividend_resolution" IS 'Minimum/available granularity of dividend cash flow data from this brokerage feed (daily/weekly/monthly/quarterly/unknown)';



COMMENT ON COLUMN "public"."portfolio_brokerages"."dividend_resolution_note" IS 'Human-readable explanation shown in UI when this source is active';



CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_brokerages_brokerage_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_brokerages_brokerage_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."portfolio_brokerages_brokerage_id_seq" OWNED BY "public"."portfolio_brokerages"."brokerage_id";



CREATE TABLE IF NOT EXISTS "public"."portfolio_cash_activity" (
    "activity_id" integer NOT NULL,
    "account_id" integer NOT NULL,
    "activity_date" "date" NOT NULL,
    "activity_type" character varying(50) NOT NULL,
    "amount" numeric(15,2) NOT NULL,
    "currency" character varying(3),
    "description" "text",
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."portfolio_cash_activity" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_cash_activity_activity_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_cash_activity_activity_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."portfolio_cash_activity_activity_id_seq" OWNED BY "public"."portfolio_cash_activity"."activity_id";



CREATE TABLE IF NOT EXISTS "public"."portfolio_dividends" (
    "dividend_id" bigint NOT NULL,
    "account_id" bigint NOT NULL,
    "company_id" integer,
    "transaction_id" bigint,
    "symbol" character varying(20) NOT NULL,
    "payment_date" "date" NOT NULL,
    "amount" numeric(20,8) NOT NULL,
    "currency" character varying(3) DEFAULT 'CAD'::character varying NOT NULL,
    "fiscal_year" integer NOT NULL,
    "fiscal_month" integer NOT NULL,
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."portfolio_dividends" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_dividends_dividend_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_dividends_dividend_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."portfolio_dividends_dividend_id_seq" OWNED BY "public"."portfolio_dividends"."dividend_id";



CREATE TABLE IF NOT EXISTS "public"."portfolio_events" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "event_type" "text" NOT NULL,
    "event_version" integer DEFAULT 1 NOT NULL,
    "aggregate_id" "text" NOT NULL,
    "aggregate_type" "text" NOT NULL,
    "data" "jsonb" NOT NULL,
    "metadata" "jsonb" DEFAULT '{}'::"jsonb",
    "idempotency_key" "text",
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."portfolio_events" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."portfolio_holding_lots" (
    "lot_id" bigint NOT NULL,
    "account_id" integer NOT NULL,
    "security_id" bigint NOT NULL,
    "quantity" numeric(18,8) NOT NULL,
    "cost_basis" numeric(18,6) DEFAULT 0 NOT NULL,
    "currency" character varying(3) NOT NULL,
    "source" "text" NOT NULL,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT "portfolio_holding_lots_quantity_check" CHECK (("quantity" > (0)::numeric))
);


ALTER TABLE "public"."portfolio_holding_lots" OWNER TO "postgres";


COMMENT ON TABLE "public"."portfolio_holding_lots" IS 'Security-level quantity split derived from event currency. Required to value mixed direct/CDR positions such as account 9 META.';



CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_holding_lots_lot_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_holding_lots_lot_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."portfolio_holding_lots_lot_id_seq" OWNED BY "public"."portfolio_holding_lots"."lot_id";



CREATE TABLE IF NOT EXISTS "public"."portfolio_holdings" (
    "holding_id" bigint NOT NULL,
    "account_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "symbol" character varying(20) NOT NULL,
    "quantity" numeric(20,8) NOT NULL,
    "average_cost" numeric(20,8) NOT NULL,
    "total_cost" numeric(20,8) NOT NULL,
    "realized_gain_loss" numeric(20,8) DEFAULT 0,
    "currency" character varying(3) DEFAULT 'USD'::character varying NOT NULL,
    "first_purchase_date" "date",
    "last_transaction_date" "date",
    "computed_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "exchange_override" "text",
    "security_id" bigint
);


ALTER TABLE "public"."portfolio_holdings" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_holdings_holding_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_holdings_holding_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."portfolio_holdings_holding_id_seq" OWNED BY "public"."portfolio_holdings"."holding_id";



CREATE TABLE IF NOT EXISTS "public"."portfolio_import_history" (
    "import_id" bigint NOT NULL,
    "user_id" integer NOT NULL,
    "brokerage_id" integer NOT NULL,
    "import_batch_id" "uuid" NOT NULL,
    "csv_hash" character varying(64) NOT NULL,
    "csv_filename" character varying(255),
    "csv_size_bytes" bigint,
    "total_rows" integer DEFAULT 0 NOT NULL,
    "imported_rows" integer DEFAULT 0 NOT NULL,
    "duplicate_rows" integer DEFAULT 0,
    "error_rows" integer DEFAULT 0,
    "account_filter" "jsonb",
    "accounts_created" integer DEFAULT 0,
    "accounts_updated" integer DEFAULT 0,
    "symbols_created" integer DEFAULT 0,
    "status" character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    "error_message" "text",
    "started_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "completed_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "rows_parsed" integer DEFAULT 0,
    CONSTRAINT "portfolio_import_history_status_check" CHECK ((("status")::"text" = ANY ((ARRAY['pending'::character varying, 'processing'::character varying, 'completed'::character varying, 'failed'::character varying])::"text"[])))
);


ALTER TABLE "public"."portfolio_import_history" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_import_history_import_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_import_history_import_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."portfolio_import_history_import_id_seq" OWNED BY "public"."portfolio_import_history"."import_id";



CREATE OR REPLACE VIEW "public"."portfolio_monthly_dividends" AS
 SELECT "account_id",
    "fiscal_year",
    "fiscal_month",
    "count"(*) AS "payment_count",
    "sum"("amount") AS "total_amount",
    "count"(DISTINCT "company_id") AS "paying_companies"
   FROM "public"."portfolio_dividends"
  GROUP BY "account_id", "fiscal_year", "fiscal_month"
  ORDER BY "account_id", "fiscal_year" DESC, "fiscal_month" DESC;


ALTER VIEW "public"."portfolio_monthly_dividends" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_performance_performance_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_performance_performance_id_seq" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."portfolio_performance" (
    "snapshot_id" integer NOT NULL,
    "account_id" bigint NOT NULL,
    "snapshot_date" "date" NOT NULL,
    "total_value" numeric(20,8) NOT NULL,
    "cost_basis" numeric(15,2) DEFAULT 0 NOT NULL,
    "net_deposits" numeric(15,2) DEFAULT 0 NOT NULL,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "total_cost" numeric(20,8) NOT NULL,
    "cash_balance" numeric(20,8) DEFAULT 0 NOT NULL,
    "total_gain_loss" numeric(20,8),
    "total_gain_loss_pct" numeric(10,4),
    "day_change" numeric(20,8),
    "day_change_pct" numeric(10,4),
    "ytd_gain_loss" numeric(20,8),
    "ytd_gain_loss_pct" numeric(10,4),
    "ytd_dividends" numeric(20,8) DEFAULT 0,
    "total_dividends" numeric(20,8) DEFAULT 0,
    "computed_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "currency" character varying(3) DEFAULT 'CAD'::character varying NOT NULL,
    "performance_id" bigint DEFAULT "nextval"('"public"."portfolio_performance_performance_id_seq"'::"regclass") NOT NULL
);


ALTER TABLE "public"."portfolio_performance" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_performance_snapshot_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_performance_snapshot_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."portfolio_performance_snapshot_id_seq" OWNED BY "public"."portfolio_performance"."snapshot_id";



CREATE TABLE IF NOT EXISTS "public"."portfolio_snapshots" (
    "id" bigint NOT NULL,
    "account_id" integer NOT NULL,
    "snapshot_date" "date" NOT NULL,
    "total_value" numeric(15,2) NOT NULL,
    "holdings_market_value" numeric(15,2) DEFAULT 0.00 NOT NULL,
    "cost_basis" numeric(15,2) NOT NULL,
    "cash_balance" numeric(15,2) DEFAULT 0.00 NOT NULL,
    "net_deposits" numeric(15,2) DEFAULT 0.00 NOT NULL,
    "holdings_json" "jsonb",
    "data_quality_flag" "text" DEFAULT 'OK'::"text" NOT NULL,
    "job_id" "text" NOT NULL,
    "computed_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "fx_unconverted_count" integer DEFAULT 0 NOT NULL
);


ALTER TABLE "public"."portfolio_snapshots" OWNER TO "postgres";


COMMENT ON COLUMN "public"."portfolio_snapshots"."fx_unconverted_count" IS 'Count of holdings_json entries with fx_applied=false on this snapshot. >0 marks the date as an unconverted-FX artifact for performance smoothing. Persisted so the chart read never has to ship holdings_json.';



CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_snapshots_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_snapshots_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."portfolio_snapshots_id_seq" OWNED BY "public"."portfolio_snapshots"."id";



CREATE TABLE IF NOT EXISTS "public"."portfolio_transactions" (
    "transaction_id" bigint NOT NULL,
    "account_id" bigint NOT NULL,
    "company_id" integer,
    "transaction_date" "date" NOT NULL,
    "settlement_date" "date",
    "activity_type" character varying(50) NOT NULL,
    "activity_sub_type" character varying(50),
    "direction" character varying(10),
    "symbol" character varying(50),
    "security_name" "text",
    "currency" character varying(3) DEFAULT 'CAD'::character varying NOT NULL,
    "quantity" numeric(20,8),
    "unit_price" numeric(20,8),
    "commission" numeric(20,8) DEFAULT 0,
    "net_cash_amount" numeric(20,8),
    "import_batch_id" "uuid",
    "raw_data" "jsonb",
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "entry_source" character varying(20) DEFAULT 'csv_import'::character varying NOT NULL,
    "created_by_user_id" integer
);


ALTER TABLE "public"."portfolio_transactions" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_transactions_transaction_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_transactions_transaction_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."portfolio_transactions_transaction_id_seq" OWNED BY "public"."portfolio_transactions"."transaction_id";



CREATE OR REPLACE VIEW "public"."portfolio_user_import_history" AS
 SELECT "pih"."import_id",
    "pih"."user_id",
    "pih"."import_batch_id",
    "pih"."csv_filename",
    "pih"."csv_size_bytes",
    "pih"."total_rows",
    "pih"."imported_rows",
    "pih"."duplicate_rows",
    "pih"."status",
    "pih"."started_at",
    "pih"."completed_at",
    "pb"."brokerage_name",
    "pb"."brokerage_code",
    "count"(DISTINCT "pa"."account_id") AS "accounts_affected"
   FROM ((("public"."portfolio_import_history" "pih"
     JOIN "public"."portfolio_brokerages" "pb" ON (("pih"."brokerage_id" = "pb"."brokerage_id")))
     LEFT JOIN "public"."portfolio_transactions" "pt" ON (("pt"."import_batch_id" = "pih"."import_batch_id")))
     LEFT JOIN "public"."portfolio_accounts" "pa" ON (("pt"."account_id" = "pa"."account_id")))
  GROUP BY "pih"."import_id", "pih"."user_id", "pih"."import_batch_id", "pih"."csv_filename", "pih"."csv_size_bytes", "pih"."total_rows", "pih"."imported_rows", "pih"."duplicate_rows", "pih"."status", "pih"."started_at", "pih"."completed_at", "pb"."brokerage_name", "pb"."brokerage_code"
  ORDER BY "pih"."started_at" DESC;


ALTER VIEW "public"."portfolio_user_import_history" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."portfolio_value_series" (
    "id" bigint NOT NULL,
    "account_key" "text" NOT NULL,
    "series_date" "date" NOT NULL,
    "total_value" numeric(18,4) NOT NULL,
    "holdings_market_value" numeric(18,4) DEFAULT 0 NOT NULL,
    "cost_basis" numeric(18,4) DEFAULT 0 NOT NULL,
    "cash_balance" numeric(18,4) DEFAULT 0 NOT NULL,
    "net_deposits" numeric(18,4) DEFAULT 0 NOT NULL,
    "fx_unconverted_count" integer DEFAULT 0 NOT NULL,
    "points_used" integer DEFAULT 0 NOT NULL,
    "fingerprint" "text" NOT NULL,
    "computed_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "last_mark_date" "date" NOT NULL,
    "locf_filled" integer DEFAULT 0 NOT NULL,
    "spike_suppressed" integer DEFAULT 0 NOT NULL
);


ALTER TABLE "public"."portfolio_value_series" OWNER TO "postgres";


COMMENT ON TABLE "public"."portfolio_value_series" IS 'Materialised portfolio value curve; one row per (account set, date). Sliced by period on read, rebuilt only when the input fingerprint changes.';



COMMENT ON COLUMN "public"."portfolio_value_series"."account_key" IS 'Sorted comma-joined account ids identifying the account set.';



COMMENT ON COLUMN "public"."portfolio_value_series"."points_used" IS 'How many account snapshots contributed to this date. Distinguishes a fully-observed date from a LOCF-filled one.';



COMMENT ON COLUMN "public"."portfolio_value_series"."fingerprint" IS 'SHA-256(32) over account_key and the ordered snapshot input rows. Mismatch => rebuild, never serve.';



COMMENT ON COLUMN "public"."portfolio_value_series"."last_mark_date" IS 'Latest date covered by this build; earlier rows are frozen and only the tail is recomputed next run.';



CREATE SEQUENCE IF NOT EXISTS "public"."portfolio_value_series_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."portfolio_value_series_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."portfolio_value_series_id_seq" OWNED BY "public"."portfolio_value_series"."id";



CREATE TABLE IF NOT EXISTS "public"."price_history" (
    "company_id" integer NOT NULL,
    "price_date" "date" NOT NULL,
    "open_price" numeric(16,4),
    "close_price" numeric(16,4) NOT NULL,
    "high_price" numeric(16,4),
    "low_price" numeric(16,4),
    "volume" bigint,
    "data_source" character varying(50) DEFAULT 'defeat_beta'::character varying NOT NULL,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "adjustment_factor" numeric(20,15),
    "adj_close" numeric(16,4)
);


ALTER TABLE "public"."price_history" OWNER TO "postgres";


COMMENT ON COLUMN "public"."price_history"."adjustment_factor" IS 'Multiplier converting this row''s raw close_price to the current share-count scale: product of split factors for all splits with report_date > price_date. NULL until the row is re-written by the fixed pipeline (014).';



COMMENT ON COLUMN "public"."price_history"."adj_close" IS 'Materialised split-adjusted close = close_price x adjustment_factor. NULL until the row is re-written by the fixed pipeline (014); readers coalesce to close_price meanwhile.';



CREATE TABLE IF NOT EXISTS "public"."price_source_preferences" (
    "id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "exchange" "text" NOT NULL,
    "preferred_source" "text" NOT NULL
);


ALTER TABLE "public"."price_source_preferences" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."price_source_preferences_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."price_source_preferences_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."price_source_preferences_id_seq" OWNED BY "public"."price_source_preferences"."id";



CREATE TABLE IF NOT EXISTS "public"."price_sources" (
    "id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "exchange" "text" NOT NULL,
    "price" numeric(12,4),
    "currency" "text" DEFAULT 'USD'::"text" NOT NULL,
    "source" "text" NOT NULL,
    "fetched_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "ttl_seconds" integer DEFAULT 300 NOT NULL,
    "data_quality" "text" DEFAULT 'OK'::"text" NOT NULL
);


ALTER TABLE "public"."price_sources" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."price_sources_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."price_sources_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."price_sources_id_seq" OWNED BY "public"."price_sources"."id";



CREATE TABLE IF NOT EXISTS "public"."projection_checkpoint" (
    "id" integer DEFAULT 1 NOT NULL,
    "last_seq_id" bigint DEFAULT 0 NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."projection_checkpoint" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."quotes" (
    "security_id" bigint NOT NULL,
    "current_price" numeric(14,6),
    "open_price" numeric(14,6),
    "high_price" numeric(14,6),
    "low_price" numeric(14,6),
    "close_price" numeric(14,6),
    "volume" bigint,
    "market_state" character varying(20),
    "source" "text" NOT NULL,
    "is_stale" boolean DEFAULT true NOT NULL,
    "last_updated" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


ALTER TABLE "public"."quotes" OWNER TO "postgres";


COMMENT ON TABLE "public"."quotes" IS 'Quote keyed by security_id. Replaces company_id-keyed current_market_data as the pricing source.';



CREATE TABLE IF NOT EXISTS "public"."resource_locks" (
    "resource_type" "text" NOT NULL,
    "resource_id" "text" NOT NULL,
    "lock_type" "text" NOT NULL,
    "owner_id" "text" NOT NULL,
    "lease_token" "uuid" NOT NULL,
    "leased_until" timestamp with time zone NOT NULL,
    "heartbeat_at" timestamp with time zone,
    "created_at" timestamp with time zone DEFAULT "now"()
);


ALTER TABLE "public"."resource_locks" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."revenue_forecast" (
    "forecast_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "report_date" "date" NOT NULL,
    "period_type" character varying(20) NOT NULL,
    "estimate_revenue_growth" numeric(8,4),
    "number_of_analysts" integer,
    "estimate_avg_revenue" numeric(20,2),
    "estimate_high_revenue" numeric(20,2),
    "estimate_low_revenue" numeric(20,2),
    "year_ago_estimate_avg_revenue" numeric(20,2),
    "currency" character varying(5) DEFAULT 'USD'::character varying,
    "provider" character varying(50) DEFAULT 'defeatbeta'::character varying,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."revenue_forecast" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."risk_ai_narratives" (
    "id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "narrative_type" character varying(50) DEFAULT 'risk_assessment'::character varying NOT NULL,
    "model" character varying(100) DEFAULT 'openrouter/default'::character varying NOT NULL,
    "narrative" "text" NOT NULL,
    "summary" "text",
    "generated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "generation_time_ms" integer
);


ALTER TABLE "public"."risk_ai_narratives" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."risk_ai_narratives_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."risk_ai_narratives_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."risk_ai_narratives_id_seq" OWNED BY "public"."risk_ai_narratives"."id";



CREATE TABLE IF NOT EXISTS "public"."scheduler_locks" (
    "lock_id" character varying(100) NOT NULL,
    "company_id" integer NOT NULL,
    "acquired_at" timestamp with time zone NOT NULL,
    "expires_at" timestamp with time zone NOT NULL,
    "lock_type" character varying(50) DEFAULT 'financial_refresh'::character varying,
    CONSTRAINT "check_lock_expiry" CHECK (("expires_at" > "acquired_at"))
);


ALTER TABLE "public"."scheduler_locks" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."scheduler_run_history" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "scheduler_name" "text" NOT NULL,
    "planned_at" timestamp with time zone NOT NULL,
    "jobs_enqueued" integer DEFAULT 0,
    "status" "text",
    "error" "text",
    "duration_ms" integer
);


ALTER TABLE "public"."scheduler_run_history" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."scheduler_state" (
    "scheduler_name" "text" NOT NULL,
    "enabled" boolean DEFAULT true,
    "interval_hours" numeric,
    "last_planned_at" timestamp with time zone,
    "last_status" "text",
    "last_error" "text",
    "next_due_at" timestamp with time zone,
    "updated_at" timestamp with time zone DEFAULT "now"()
);


ALTER TABLE "public"."scheduler_state" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."securities" (
    "security_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "symbol" "text" NOT NULL,
    "exchange" "text" NOT NULL,
    "kind" "text" NOT NULL,
    "currency" character varying(3) NOT NULL,
    "provider_symbol" "text" NOT NULL,
    "underlying_security_id" bigint,
    "cdr_ratio" numeric(10,2),
    "provenance" "text" DEFAULT 'migration_020'::"text" NOT NULL,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT "ck_securities_cdr_ratio" CHECK (((("kind" = 'CDR'::"text") AND ("cdr_ratio" IS NOT NULL) AND ("underlying_security_id" IS NOT NULL)) OR (("kind" <> 'CDR'::"text") AND ("cdr_ratio" IS NULL) AND ("underlying_security_id" IS NULL)))),
    CONSTRAINT "ck_securities_provider_symbol_single_suffix" CHECK ((("provider_symbol" IS NULL) OR ("provider_symbol" !~* '(\.TO|\.NE|\.V)\1+$'::"text"))),
    CONSTRAINT "securities_kind_check" CHECK (("kind" = ANY (ARRAY['COMMON'::"text", 'CDR'::"text", 'ETF'::"text", 'FUND'::"text", 'INDEX'::"text"])))
);


ALTER TABLE "public"."securities" OWNER TO "postgres";


COMMENT ON TABLE "public"."securities" IS 'One row per tradable listing. companies remains the issuer/legacy compatibility table; exchange and currency here are the selected listing identity.';



COMMENT ON COLUMN "public"."securities"."provider_symbol" IS 'Canonical yfinance symbol for this listing; exchange suffix is applied exactly once (see domain.listing_identity.provider_symbol_for).';



COMMENT ON CONSTRAINT "ck_securities_provider_symbol_single_suffix" ON "public"."securities" IS 'Rejects a repeated trailing exchange suffix in a yfinance provider symbol; see migrations 020/021 and domain.listing_identity.normalize_provider_symbol.';



CREATE SEQUENCE IF NOT EXISTS "public"."securities_security_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."securities_security_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."securities_security_id_seq" OWNED BY "public"."securities"."security_id";



CREATE TABLE IF NOT EXISTS "public"."security_master" (
    "company_id" integer NOT NULL,
    "symbol" "text" NOT NULL,
    "isin" "text",
    "cusip" "text",
    "sedol" "text",
    "exchange" "text",
    "asset_class" "text" DEFAULT 'equity'::"text",
    "currency" "text" DEFAULT 'USD'::"text",
    "first_seen" timestamp with time zone DEFAULT "now"() NOT NULL,
    "last_updated" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."security_master" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."splits" (
    "split_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "report_date" "date" NOT NULL,
    "split_factor" character varying(20) NOT NULL,
    "reverse_split" boolean DEFAULT false,
    "data_source" character varying(50) DEFAULT 'defeatbeta'::character varying,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "processed" boolean DEFAULT false
);


ALTER TABLE "public"."splits" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."splits_split_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."splits_split_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."splits_split_id_seq" OWNED BY "public"."splits"."split_id";



CREATE OR REPLACE VIEW "public"."super_investor_current_holdings" AS
 SELECT "h"."company_id",
    "c"."ticker_symbol",
    "c"."company_name",
    "i"."investor_name",
    "i"."firm_name",
    "i"."investor_tag",
    "i"."investment_style",
    "h"."shares_held",
    "h"."position_value",
    "h"."portfolio_weight",
    "h"."change_type",
    "h"."shares_change_pct",
    "h"."quarter_end_date",
    "h"."filing_date"
   FROM (("public"."institutional_holdings" "h"
     JOIN "public"."institutional_investors" "i" ON (("h"."investor_id" = "i"."investor_id")))
     JOIN "public"."companies" "c" ON (("h"."company_id" = "c"."company_id")))
  WHERE (("i"."is_super_investor" = true) AND ("h"."quarter_end_date" = ( SELECT "max"("institutional_holdings"."quarter_end_date") AS "max"
           FROM "public"."institutional_holdings"
          WHERE ("institutional_holdings"."investor_id" = "h"."investor_id"))));


ALTER VIEW "public"."super_investor_current_holdings" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."upcoming_dividend_events" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "company_id" integer NOT NULL,
    "data_source" character varying(50) NOT NULL,
    "ex_dividend_date" "date" NOT NULL,
    "trust_score" numeric(3,2) DEFAULT 0.0 NOT NULL,
    "status" character varying(20) DEFAULT 'predicted'::character varying NOT NULL,
    "source_observed_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "now"(),
    "updated_at" timestamp with time zone DEFAULT "now"(),
    CONSTRAINT "upcoming_dividend_events_status_check" CHECK ((("status")::"text" = ANY ((ARRAY['predicted'::character varying, 'provider_reported'::character varying])::"text"[])))
);


ALTER TABLE "public"."upcoming_dividend_events" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."users" (
    "user_id" integer NOT NULL,
    "email" character varying(255) NOT NULL,
    "username" character varying(100),
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "last_signed_in" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "preferred_currency" character varying(3) DEFAULT 'USD'::character varying NOT NULL,
    "auth_id" "text",
    "timezone" character varying(50) DEFAULT 'America/New_York'::character varying NOT NULL,
    "first_name" "text",
    "last_name" "text",
    "avatar_url" "text",
    CONSTRAINT "check_timezone_format" CHECK ((("timezone")::"text" ~ '^[A-Za-z_]+(/[A-Za-z_]+)?(/[A-Za-z_]+)?$'::"text")),
    CONSTRAINT "check_valid_timezone" CHECK ((("timezone")::"text" ~ '^[A-Za-z_]+(/[A-Za-z_]+)?(/[A-Za-z_]+)?$'::"text"))
);


ALTER TABLE "public"."users" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."users_user_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."users_user_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."users_user_id_seq" OWNED BY "public"."users"."user_id";



CREATE TABLE IF NOT EXISTS "public"."valuation_runs" (
    "valuation_run_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "method" character varying(40) NOT NULL,
    "run_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "run_by_user_id" integer,
    "input_snapshot" "jsonb" NOT NULL,
    "assumption_snapshot" "jsonb" NOT NULL,
    "output_snapshot" "jsonb" NOT NULL,
    "data_version_tag" character varying(100),
    "notes" "text",
    CONSTRAINT "valuation_runs_method_check" CHECK ((("method")::"text" = ANY ((ARRAY['rule1'::character varying, 'ddm_gordon'::character varying, 'ddm_two_stage'::character varying, 'dcf'::character varying, 'owner_earnings'::character varying, 'relative'::character varying, 'canslim'::character varying, 'residual_income'::character varying, 'magic_formula'::character varying])::"text"[])))
);


ALTER TABLE "public"."valuation_runs" OWNER TO "postgres";


CREATE OR REPLACE VIEW "public"."v_dcf_valuations" AS
 SELECT "valuation_run_id",
    "company_id",
    "run_at" AS "analysis_date",
    "run_by_user_id",
    (("output_snapshot" -> 'valuation'::"text") ->> 'terminalMethod'::"text") AS "terminal_method",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'forecastYears'::"text"))::integer AS "forecast_years",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'waccUsed'::"text"))::numeric AS "wacc_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'terminalGrowthRateUsed'::"text"))::numeric AS "terminal_growth_rate",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'baseFcf'::"text"))::numeric AS "base_fcf",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'baseFcfFiscalYear'::"text"))::integer AS "base_fcf_fiscal_year",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'totalPvFcf'::"text"))::numeric AS "total_pv_fcf",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'terminalValue'::"text"))::numeric AS "terminal_value",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'pvTerminalValue'::"text"))::numeric AS "pv_terminal_value",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'enterpriseValue'::"text"))::numeric AS "enterprise_value",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'netDebtUsed'::"text"))::numeric AS "net_debt_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'equityValue'::"text"))::numeric AS "equity_value",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'sharesOutstanding'::"text"))::numeric AS "shares_outstanding",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'intrinsicValuePerShare'::"text"))::numeric AS "intrinsic_value_per_share",
    ((("output_snapshot" -> 'applicability'::"text") ->> 'score'::"text"))::integer AS "suitability_score",
    (("output_snapshot" -> 'applicability'::"text") ->> 'category'::"text") AS "suitability_category",
    "notes"
   FROM "public"."valuation_runs" "vr"
  WHERE (("method")::"text" = 'dcf'::"text");


ALTER VIEW "public"."v_dcf_valuations" OWNER TO "postgres";


CREATE OR REPLACE VIEW "public"."v_ddm_valuations" AS
 SELECT "valuation_run_id",
    "company_id",
    "run_at" AS "analysis_date",
    "run_by_user_id",
    "method",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'currentDps'::"text"))::numeric AS "current_dps",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'nextYearDps'::"text"))::numeric AS "next_year_dps",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'dividendGrowthRate'::"text"))::numeric AS "dividend_growth_rate",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'requiredReturn'::"text"))::numeric AS "required_return",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'intrinsicValue'::"text"))::numeric AS "intrinsic_value",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'highGrowthYears'::"text"))::integer AS "high_growth_years",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'highGrowthRate'::"text"))::numeric AS "high_growth_rate",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'stableGrowthRate'::"text"))::numeric AS "stable_growth_rate",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'pvStage1'::"text"))::numeric AS "pv_stage1",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'pvTerminal'::"text"))::numeric AS "pv_terminal",
    ((("output_snapshot" -> 'applicability'::"text") ->> 'score'::"text"))::integer AS "suitability_score",
    (("output_snapshot" -> 'applicability'::"text") ->> 'category'::"text") AS "suitability_category",
    "notes"
   FROM "public"."valuation_runs" "vr"
  WHERE (("method")::"text" = ANY (ARRAY[('ddm_gordon'::character varying)::"text", ('ddm_two_stage'::character varying)::"text"]));


ALTER VIEW "public"."v_ddm_valuations" OWNER TO "postgres";


CREATE OR REPLACE VIEW "public"."v_owner_earnings_valuations" AS
 SELECT "valuation_run_id",
    "company_id",
    "run_at" AS "analysis_date",
    "run_by_user_id",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'baseOe'::"text"))::numeric AS "base_oe",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'baseOeFiscalYear'::"text"))::integer AS "base_oe_fiscal_year",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'netIncomeUsed'::"text"))::numeric AS "net_income_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'daUsed'::"text"))::numeric AS "da_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'capexUsed'::"text"))::numeric AS "capex_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'wcChangeUsed'::"text"))::numeric AS "wc_change_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'forecastYears'::"text"))::integer AS "forecast_years",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'discountRateUsed'::"text"))::numeric AS "discount_rate_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'oeGrowthRateUsed'::"text"))::numeric AS "oe_growth_rate_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'terminalGrowthRateUsed'::"text"))::numeric AS "terminal_growth_rate_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'maintenanceCapexRatioUsed'::"text"))::numeric AS "maintenance_capex_ratio",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'totalPvOe'::"text"))::numeric AS "total_pv_oe",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'terminalValue'::"text"))::numeric AS "terminal_value",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'pvTerminalValue'::"text"))::numeric AS "pv_terminal_value",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'enterpriseValue'::"text"))::numeric AS "enterprise_value",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'netDebtUsed'::"text"))::numeric AS "net_debt_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'equityValue'::"text"))::numeric AS "equity_value",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'sharesOutstanding'::"text"))::numeric AS "shares_outstanding",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'intrinsicValuePerShare'::"text"))::numeric AS "intrinsic_value_per_share",
    ((("output_snapshot" -> 'applicability'::"text") ->> 'score'::"text"))::integer AS "suitability_score",
    (("output_snapshot" -> 'applicability'::"text") ->> 'category'::"text") AS "suitability_category",
    "notes"
   FROM "public"."valuation_runs" "vr"
  WHERE (("method")::"text" = 'owner_earnings'::"text");


ALTER VIEW "public"."v_owner_earnings_valuations" OWNER TO "postgres";


CREATE OR REPLACE VIEW "public"."v_residual_income_valuations" AS
 SELECT "valuation_run_id",
    "company_id",
    "run_at" AS "analysis_date",
    "run_by_user_id",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'eps0'::"text"))::numeric AS "eps0",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'bvPerShare'::"text"))::numeric AS "bv_per_share",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'roe0'::"text"))::numeric AS "roe0",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'ri0PerShare'::"text"))::numeric AS "ri0_per_share",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'bvFiscalYear'::"text"))::integer AS "bv_fiscal_year",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'costOfEquityUsed'::"text"))::numeric AS "cost_of_equity",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'betaUsed'::"text"))::numeric AS "beta_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'rfUsed'::"text"))::numeric AS "rf_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'erpUsed'::"text"))::numeric AS "erp_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'forecastYears'::"text"))::integer AS "forecast_years",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'riGrowthRateUsed'::"text"))::numeric AS "ri_growth_rate_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'terminalGrowthRateUsed'::"text"))::numeric AS "terminal_growth_rate_used",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'totalPvRiPerShare'::"text"))::numeric AS "total_pv_ri_per_share",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'terminalValueRi'::"text"))::numeric AS "terminal_value_ri",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'pvTerminalRiPerShare'::"text"))::numeric AS "pv_terminal_ri_per_share",
    ((("output_snapshot" -> 'valuation'::"text") ->> 'intrinsicValuePerShare'::"text"))::numeric AS "intrinsic_value_per_share",
    ((("output_snapshot" -> 'applicability'::"text") ->> 'score'::"text"))::integer AS "suitability_score",
    (("output_snapshot" -> 'applicability'::"text") ->> 'category'::"text") AS "suitability_category",
    "notes"
   FROM "public"."valuation_runs" "vr"
  WHERE (("method")::"text" = 'residual_income'::"text");


ALTER VIEW "public"."v_residual_income_valuations" OWNER TO "postgres";


CREATE OR REPLACE VIEW "public"."v_valuation_latest_runs" AS
 SELECT DISTINCT ON ("company_id", "method") "valuation_run_id",
    "company_id",
    "method",
    "run_at",
    "run_by_user_id",
    "data_version_tag",
    "input_snapshot",
    "assumption_snapshot",
    "output_snapshot",
    "notes"
   FROM "public"."valuation_runs"
  ORDER BY "company_id", "method", "run_at" DESC;


ALTER VIEW "public"."v_valuation_latest_runs" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."valuation_diagnostics" (
    "diag_id" bigint NOT NULL,
    "company_id" integer NOT NULL,
    "method" character varying(40) NOT NULL,
    "code" character varying(40) NOT NULL,
    "severity" character varying(10) NOT NULL,
    "message" "text" NOT NULL,
    "context" "jsonb",
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT "valuation_diagnostics_severity_check" CHECK ((("severity")::"text" = ANY ((ARRAY['critical'::character varying, 'high'::character varying, 'medium'::character varying, 'low'::character varying, 'info'::character varying])::"text"[])))
);


ALTER TABLE "public"."valuation_diagnostics" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."valuation_diagnostics_diag_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."valuation_diagnostics_diag_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."valuation_diagnostics_diag_id_seq" OWNED BY "public"."valuation_diagnostics"."diag_id";



CREATE TABLE IF NOT EXISTS "public"."valuation_method_defaults" (
    "method" character varying(40) NOT NULL,
    "params" "jsonb" NOT NULL,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT "valuation_method_defaults_method_check" CHECK ((("method")::"text" = ANY ((ARRAY['rule1'::character varying, 'ddm_gordon'::character varying, 'ddm_two_stage'::character varying, 'dcf'::character varying, 'owner_earnings'::character varying, 'relative'::character varying, 'canslim'::character varying, 'residual_income'::character varying, 'magic_formula'::character varying])::"text"[])))
);


ALTER TABLE "public"."valuation_method_defaults" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."valuation_runs_valuation_run_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."valuation_runs_valuation_run_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."valuation_runs_valuation_run_id_seq" OWNED BY "public"."valuation_runs"."valuation_run_id";



CREATE TABLE IF NOT EXISTS "public"."watchlist_items" (
    "watchlist_item_id" integer NOT NULL,
    "watchlist_id" integer NOT NULL,
    "company_id" integer NOT NULL,
    "target_buy" numeric(10,2),
    "target_sell" numeric(10,2),
    "notes" "text",
    "position" integer DEFAULT 0 NOT NULL,
    "added_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    "security_id" bigint NOT NULL
);


ALTER TABLE "public"."watchlist_items" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."watchlist_items_watchlist_item_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."watchlist_items_watchlist_item_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."watchlist_items_watchlist_item_id_seq" OWNED BY "public"."watchlist_items"."watchlist_item_id";



CREATE TABLE IF NOT EXISTS "public"."watchlists" (
    "id" integer NOT NULL,
    "user_id" integer NOT NULL,
    "watchlist_name" character varying(100) DEFAULT 'My Watchlist'::character varying NOT NULL,
    "description" "text",
    "is_default" boolean DEFAULT false,
    "created_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    "updated_at" timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);


ALTER TABLE "public"."watchlists" OWNER TO "postgres";


CREATE SEQUENCE IF NOT EXISTS "public"."watchlists_id_seq"
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE "public"."watchlists_id_seq" OWNER TO "postgres";


ALTER SEQUENCE "public"."watchlists_id_seq" OWNED BY "public"."watchlists"."id";



CREATE TABLE IF NOT EXISTS "public"."worker_heartbeats" (
    "worker_id" "text" NOT NULL,
    "hostname" "text",
    "pid" integer,
    "started_at" timestamp with time zone,
    "last_hb_at" timestamp with time zone DEFAULT "now"(),
    "active_jobs" integer DEFAULT 0
);


ALTER TABLE "public"."worker_heartbeats" OWNER TO "postgres";


ALTER TABLE ONLY "public"."accounts" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."accounts_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."analyst_eps_estimates" ALTER COLUMN "estimate_id" SET DEFAULT "nextval"('"public"."analyst_eps_estimates_estimate_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."balance_sheets" ALTER COLUMN "bs_id" SET DEFAULT "nextval"('"public"."balance_sheets_bs_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."benchmark_series" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."benchmark_series_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."cash_flow_statements" ALTER COLUMN "cf_id" SET DEFAULT "nextval"('"public"."cash_flow_statements_cf_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."companies" ALTER COLUMN "company_id" SET DEFAULT "nextval"('"public"."companies_company_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."company_summary" ALTER COLUMN "summary_id" SET DEFAULT "nextval"('"public"."company_summary_summary_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."data_conflicts" ALTER COLUMN "conflict_id" SET DEFAULT "nextval"('"public"."data_conflicts_conflict_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."data_quality_events" ALTER COLUMN "event_id" SET DEFAULT "nextval"('"public"."data_quality_events_event_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."dcf_valuations" ALTER COLUMN "dcf_id" SET DEFAULT "nextval"('"public"."dcf_valuations_dcf_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."ddm_valuations" ALTER COLUMN "ddm_id" SET DEFAULT "nextval"('"public"."ddm_valuations_ddm_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."derived_financial_metrics" ALTER COLUMN "metric_id" SET DEFAULT "nextval"('"public"."derived_financial_metrics_metric_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."dividend_history" ALTER COLUMN "dividend_id" SET DEFAULT "nextval"('"public"."dividend_history_dividend_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."dividend_metrics" ALTER COLUMN "metric_id" SET DEFAULT "nextval"('"public"."dividend_metrics_metric_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."earnings" ALTER COLUMN "earnings_id" SET DEFAULT "nextval"('"public"."earnings_earnings_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."event_sequence" ALTER COLUMN "seq_id" SET DEFAULT "nextval"('"public"."event_sequence_seq_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."financial_ratios" ALTER COLUMN "ratio_id" SET DEFAULT "nextval"('"public"."financial_ratios_ratio_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."freshness_snapshot" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."freshness_snapshot_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."group_metric_stats" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."group_metric_stats_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."income_statements" ALTER COLUMN "is_id" SET DEFAULT "nextval"('"public"."income_statements_is_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."industry_multiples" ALTER COLUMN "industry_multiple_id" SET DEFAULT "nextval"('"public"."industry_multiples_industry_multiple_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."institutional_holdings" ALTER COLUMN "holding_id" SET DEFAULT "nextval"('"public"."institutional_holdings_holding_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."institutional_investors" ALTER COLUMN "investor_id" SET DEFAULT "nextval"('"public"."institutional_investors_investor_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."intrinsic_value_analysis" ALTER COLUMN "analysis_id" SET DEFAULT "nextval"('"public"."intrinsic_value_analysis_analysis_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."moat_ai_narratives" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."moat_ai_narratives_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."moat_analysis" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."moat_analysis_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."moat_keyword_evidence" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."moat_keyword_evidence_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."portfolio_accounts" ALTER COLUMN "account_id" SET DEFAULT "nextval"('"public"."portfolio_accounts_account_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."portfolio_brokerages" ALTER COLUMN "brokerage_id" SET DEFAULT "nextval"('"public"."portfolio_brokerages_brokerage_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."portfolio_cash_activity" ALTER COLUMN "activity_id" SET DEFAULT "nextval"('"public"."portfolio_cash_activity_activity_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."portfolio_dividends" ALTER COLUMN "dividend_id" SET DEFAULT "nextval"('"public"."portfolio_dividends_dividend_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."portfolio_holding_lots" ALTER COLUMN "lot_id" SET DEFAULT "nextval"('"public"."portfolio_holding_lots_lot_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."portfolio_holdings" ALTER COLUMN "holding_id" SET DEFAULT "nextval"('"public"."portfolio_holdings_holding_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."portfolio_import_history" ALTER COLUMN "import_id" SET DEFAULT "nextval"('"public"."portfolio_import_history_import_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."portfolio_performance" ALTER COLUMN "snapshot_id" SET DEFAULT "nextval"('"public"."portfolio_performance_snapshot_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."portfolio_snapshots" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."portfolio_snapshots_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."portfolio_transactions" ALTER COLUMN "transaction_id" SET DEFAULT "nextval"('"public"."portfolio_transactions_transaction_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."portfolio_value_series" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."portfolio_value_series_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."price_source_preferences" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."price_source_preferences_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."price_sources" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."price_sources_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."risk_ai_narratives" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."risk_ai_narratives_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."securities" ALTER COLUMN "security_id" SET DEFAULT "nextval"('"public"."securities_security_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."splits" ALTER COLUMN "split_id" SET DEFAULT "nextval"('"public"."splits_split_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."users" ALTER COLUMN "user_id" SET DEFAULT "nextval"('"public"."users_user_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."valuation_diagnostics" ALTER COLUMN "diag_id" SET DEFAULT "nextval"('"public"."valuation_diagnostics_diag_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."valuation_runs" ALTER COLUMN "valuation_run_id" SET DEFAULT "nextval"('"public"."valuation_runs_valuation_run_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."watchlist_items" ALTER COLUMN "watchlist_item_id" SET DEFAULT "nextval"('"public"."watchlist_items_watchlist_item_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."watchlists" ALTER COLUMN "id" SET DEFAULT "nextval"('"public"."watchlists_id_seq"'::"regclass");



ALTER TABLE ONLY "public"."_deprecated_derived_financial_metrics"
    ADD CONSTRAINT "_deprecated_derived_financial_metrics_pkey" PRIMARY KEY ("metric_id");



ALTER TABLE ONLY "public"."_deprecated_derived_financial_metrics"
    ADD CONSTRAINT "_deprecated_uq_derived_fin_metrics" UNIQUE ("company_id", "fiscal_year");



ALTER TABLE ONLY "public"."accounts"
    ADD CONSTRAINT "accounts_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."aggregation_state"
    ADD CONSTRAINT "aggregation_state_pkey" PRIMARY KEY ("aggregation_id");



ALTER TABLE ONLY "public"."analysis_history"
    ADD CONSTRAINT "analysis_history_pkey" PRIMARY KEY ("history_id");



ALTER TABLE ONLY "public"."analyst_eps_estimates"
    ADD CONSTRAINT "analyst_eps_estimates_pkey" PRIMARY KEY ("estimate_id");



ALTER TABLE ONLY "public"."analyst_eps_estimates"
    ADD CONSTRAINT "analyst_eps_estimates_uq" UNIQUE ("company_id", "fiscal_year", "provider", "estimate_date");



ALTER TABLE ONLY "public"."balance_sheets"
    ADD CONSTRAINT "balance_sheets_pkey" PRIMARY KEY ("bs_id");



ALTER TABLE ONLY "public"."benchmark_config"
    ADD CONSTRAINT "benchmark_config_pkey" PRIMARY KEY ("role");



ALTER TABLE ONLY "public"."benchmark_series"
    ADD CONSTRAINT "benchmark_series_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."business_moat_analysis"
    ADD CONSTRAINT "business_moat_analysis_pkey" PRIMARY KEY ("moat_id");



ALTER TABLE ONLY "public"."cash_flow_statements"
    ADD CONSTRAINT "cash_flow_statements_pkey" PRIMARY KEY ("cf_id");



ALTER TABLE ONLY "public"."cdr_ratio_registry"
    ADD CONSTRAINT "cdr_ratio_registry_pkey" PRIMARY KEY ("cdr_ratio");



ALTER TABLE ONLY "public"."companies"
    ADD CONSTRAINT "companies_new_pkey" PRIMARY KEY ("company_id");



ALTER TABLE ONLY "public"."companies"
    ADD CONSTRAINT "companies_ticker_exchange_unique" UNIQUE ("ticker_symbol", "exchange");



ALTER TABLE ONLY "public"."company_refresh_requests"
    ADD CONSTRAINT "company_refresh_requests_pkey" PRIMARY KEY ("company_id", "requested_at");



ALTER TABLE ONLY "public"."company_summary"
    ADD CONSTRAINT "company_summary_pkey" PRIMARY KEY ("summary_id");



ALTER TABLE ONLY "public"."company_summary"
    ADD CONSTRAINT "company_summary_unique" UNIQUE ("company_id", "snapshot_date", "provider");



ALTER TABLE ONLY "public"."company_valuation_overrides"
    ADD CONSTRAINT "company_valuation_overrides_pk" PRIMARY KEY ("company_id", "method");



ALTER TABLE ONLY "public"."currencies"
    ADD CONSTRAINT "currencies_pkey" PRIMARY KEY ("code");



ALTER TABLE ONLY "public"."current_market_data"
    ADD CONSTRAINT "current_market_data_pkey" PRIMARY KEY ("company_id");



ALTER TABLE ONLY "public"."data_conflicts"
    ADD CONSTRAINT "data_conflicts_pkey" PRIMARY KEY ("conflict_id");



ALTER TABLE ONLY "public"."data_quality_events"
    ADD CONSTRAINT "data_quality_events_pkey" PRIMARY KEY ("event_id");



ALTER TABLE ONLY "public"."dcf_valuations"
    ADD CONSTRAINT "dcf_valuations_pkey" PRIMARY KEY ("dcf_id");



ALTER TABLE ONLY "public"."ddm_valuations"
    ADD CONSTRAINT "ddm_valuations_pkey" PRIMARY KEY ("ddm_id");



ALTER TABLE ONLY "public"."derived_financial_metrics"
    ADD CONSTRAINT "derived_financial_metrics_pkey" PRIMARY KEY ("metric_id");



ALTER TABLE ONLY "public"."dividend_history"
    ADD CONSTRAINT "dividend_history_pkey" PRIMARY KEY ("dividend_id");



ALTER TABLE ONLY "public"."dividend_metrics"
    ADD CONSTRAINT "dividend_metrics_pkey" PRIMARY KEY ("metric_id");



ALTER TABLE ONLY "public"."dividend_safety_analysis"
    ADD CONSTRAINT "dividend_safety_analysis_pkey" PRIMARY KEY ("safety_id");



ALTER TABLE ONLY "public"."earnings_forecast"
    ADD CONSTRAINT "earnings_forecast_pkey" PRIMARY KEY ("earnings_forecast_id");



ALTER TABLE ONLY "public"."earnings_forecast"
    ADD CONSTRAINT "earnings_forecast_unique" UNIQUE ("company_id", "report_date", "period_type", "provider");



ALTER TABLE ONLY "public"."earnings"
    ADD CONSTRAINT "earnings_pkey" PRIMARY KEY ("earnings_id");



ALTER TABLE ONLY "public"."event_sequence"
    ADD CONSTRAINT "event_sequence_pkey" PRIMARY KEY ("seq_id");



ALTER TABLE ONLY "public"."exchange_rates"
    ADD CONSTRAINT "exchange_rates_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."financial_health_analysis"
    ADD CONSTRAINT "financial_health_analysis_pkey" PRIMARY KEY ("health_id");



ALTER TABLE ONLY "public"."financial_ratios"
    ADD CONSTRAINT "financial_ratios_pkey" PRIMARY KEY ("ratio_id");



ALTER TABLE ONLY "public"."freshness_snapshot"
    ADD CONSTRAINT "freshness_snapshot_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."fx_rate_history"
    ADD CONSTRAINT "fx_rate_history_from_currency_to_currency_rate_date_key" UNIQUE ("from_currency", "to_currency", "rate_date");



ALTER TABLE ONLY "public"."fx_rate_history"
    ADD CONSTRAINT "fx_rate_history_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."group_metric_stats"
    ADD CONSTRAINT "group_metric_stats_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."income_statements"
    ADD CONSTRAINT "income_statements_pkey" PRIMARY KEY ("is_id");



ALTER TABLE ONLY "public"."industry_multiples"
    ADD CONSTRAINT "industry_multiples_pkey" PRIMARY KEY ("industry_multiple_id");



ALTER TABLE ONLY "public"."institutional_holdings"
    ADD CONSTRAINT "institutional_holdings_pkey" PRIMARY KEY ("holding_id");



ALTER TABLE ONLY "public"."institutional_investors"
    ADD CONSTRAINT "institutional_investors_pkey" PRIMARY KEY ("investor_id");



ALTER TABLE ONLY "public"."intrinsic_value_analysis"
    ADD CONSTRAINT "intrinsic_value_analysis_company_id_key" UNIQUE ("company_id");



ALTER TABLE ONLY "public"."intrinsic_value_analysis"
    ADD CONSTRAINT "intrinsic_value_analysis_pkey" PRIMARY KEY ("analysis_id");



ALTER TABLE ONLY "public"."job_attempts"
    ADD CONSTRAINT "job_attempts_job_id_attempt_key" UNIQUE ("job_id", "attempt");



ALTER TABLE ONLY "public"."job_attempts"
    ADD CONSTRAINT "job_attempts_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."jobs"
    ADD CONSTRAINT "jobs_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."moat_ai_narratives"
    ADD CONSTRAINT "moat_ai_narratives_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."moat_analysis"
    ADD CONSTRAINT "moat_analysis_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."moat_keyword_evidence"
    ADD CONSTRAINT "moat_keyword_evidence_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."portfolio_accounts"
    ADD CONSTRAINT "portfolio_accounts_pkey" PRIMARY KEY ("account_id");



ALTER TABLE ONLY "public"."portfolio_brokerages"
    ADD CONSTRAINT "portfolio_brokerages_brokerage_code_unique" UNIQUE ("brokerage_code");



ALTER TABLE ONLY "public"."portfolio_brokerages"
    ADD CONSTRAINT "portfolio_brokerages_pkey" PRIMARY KEY ("brokerage_id");



ALTER TABLE ONLY "public"."portfolio_cash_activity"
    ADD CONSTRAINT "portfolio_cash_activity_pkey" PRIMARY KEY ("activity_id");



ALTER TABLE ONLY "public"."portfolio_dividends"
    ADD CONSTRAINT "portfolio_dividends_pkey" PRIMARY KEY ("dividend_id");



ALTER TABLE ONLY "public"."portfolio_events"
    ADD CONSTRAINT "portfolio_events_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."portfolio_holding_lots"
    ADD CONSTRAINT "portfolio_holding_lots_pkey" PRIMARY KEY ("lot_id");



ALTER TABLE ONLY "public"."portfolio_holdings"
    ADD CONSTRAINT "portfolio_holdings_pkey" PRIMARY KEY ("holding_id");



ALTER TABLE ONLY "public"."portfolio_import_history"
    ADD CONSTRAINT "portfolio_import_history_pkey" PRIMARY KEY ("import_id");



ALTER TABLE ONLY "public"."portfolio_performance"
    ADD CONSTRAINT "portfolio_performance_pkey" PRIMARY KEY ("snapshot_id");



ALTER TABLE ONLY "public"."portfolio_snapshots"
    ADD CONSTRAINT "portfolio_snapshots_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."portfolio_transactions"
    ADD CONSTRAINT "portfolio_transactions_pkey" PRIMARY KEY ("transaction_id");



ALTER TABLE ONLY "public"."portfolio_value_series"
    ADD CONSTRAINT "portfolio_value_series_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."price_history"
    ADD CONSTRAINT "price_history_pk" PRIMARY KEY ("company_id", "price_date");



ALTER TABLE ONLY "public"."price_source_preferences"
    ADD CONSTRAINT "price_source_preferences_company_exchange_unique" UNIQUE ("company_id", "exchange");



ALTER TABLE ONLY "public"."price_source_preferences"
    ADD CONSTRAINT "price_source_preferences_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."price_sources"
    ADD CONSTRAINT "price_sources_company_exchange_unique" UNIQUE ("company_id", "exchange");



ALTER TABLE ONLY "public"."price_sources"
    ADD CONSTRAINT "price_sources_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."projection_checkpoint"
    ADD CONSTRAINT "projection_checkpoint_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."quotes"
    ADD CONSTRAINT "quotes_pkey" PRIMARY KEY ("security_id");



ALTER TABLE ONLY "public"."resource_locks"
    ADD CONSTRAINT "resource_locks_pkey" PRIMARY KEY ("resource_type", "resource_id", "lock_type");



ALTER TABLE ONLY "public"."revenue_forecast"
    ADD CONSTRAINT "revenue_forecast_pkey" PRIMARY KEY ("forecast_id");



ALTER TABLE ONLY "public"."revenue_forecast"
    ADD CONSTRAINT "revenue_forecast_unique" UNIQUE ("company_id", "report_date", "period_type", "provider");



ALTER TABLE ONLY "public"."risk_ai_narratives"
    ADD CONSTRAINT "risk_ai_narratives_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."scheduler_locks"
    ADD CONSTRAINT "scheduler_locks_company_id_key" UNIQUE ("company_id");



ALTER TABLE ONLY "public"."scheduler_locks"
    ADD CONSTRAINT "scheduler_locks_pkey" PRIMARY KEY ("lock_id");



ALTER TABLE ONLY "public"."scheduler_run_history"
    ADD CONSTRAINT "scheduler_run_history_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."scheduler_state"
    ADD CONSTRAINT "scheduler_state_pkey" PRIMARY KEY ("scheduler_name");



ALTER TABLE ONLY "public"."securities"
    ADD CONSTRAINT "securities_pkey" PRIMARY KEY ("security_id");



ALTER TABLE ONLY "public"."security_master"
    ADD CONSTRAINT "security_master_pkey" PRIMARY KEY ("company_id");



ALTER TABLE ONLY "public"."splits"
    ADD CONSTRAINT "splits_company_date_unique" UNIQUE ("company_id", "report_date");



ALTER TABLE ONLY "public"."splits"
    ADD CONSTRAINT "splits_pkey" PRIMARY KEY ("split_id");



ALTER TABLE ONLY "public"."benchmark_series"
    ADD CONSTRAINT "unique_benchmark_series_point" UNIQUE ("account_key", "symbol", "series_date");



ALTER TABLE ONLY "public"."business_moat_analysis"
    ADD CONSTRAINT "unique_company_moat_date" UNIQUE ("company_id", "analysis_date");



ALTER TABLE ONLY "public"."freshness_snapshot"
    ADD CONSTRAINT "unique_freshness_domain_asof" UNIQUE ("domain", "as_of");



ALTER TABLE ONLY "public"."financial_health_analysis"
    ADD CONSTRAINT "unique_health_analysis" UNIQUE ("company_id", "analysis_date", "fiscal_year");



ALTER TABLE ONLY "public"."portfolio_value_series"
    ADD CONSTRAINT "unique_portfolio_value_point" UNIQUE ("account_key", "series_date");



ALTER TABLE ONLY "public"."exchange_rates"
    ADD CONSTRAINT "unique_rate_per_day" UNIQUE ("base_currency", "target_currency", "rate_date");



ALTER TABLE ONLY "public"."dividend_safety_analysis"
    ADD CONSTRAINT "unique_safety_analysis" UNIQUE ("company_id", "analysis_date", "fiscal_year");



ALTER TABLE ONLY "public"."upcoming_dividend_events"
    ADD CONSTRAINT "unique_source_opinion" UNIQUE ("company_id", "data_source");



ALTER TABLE ONLY "public"."watchlists"
    ADD CONSTRAINT "unique_user_watchlist_name" UNIQUE ("user_id", "watchlist_name");



ALTER TABLE ONLY "public"."watchlist_items"
    ADD CONSTRAINT "unique_watchlist_security" UNIQUE ("watchlist_id", "security_id");



ALTER TABLE ONLY "public"."upcoming_dividend_events"
    ADD CONSTRAINT "upcoming_dividend_events_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."balance_sheets"
    ADD CONSTRAINT "uq_balance_sheets_company_fiscal" UNIQUE ("company_id", "fiscal_year", "fiscal_quarter");



ALTER TABLE ONLY "public"."cash_flow_statements"
    ADD CONSTRAINT "uq_cash_flows_company_fiscal" UNIQUE ("company_id", "fiscal_year", "fiscal_quarter");



ALTER TABLE ONLY "public"."derived_financial_metrics"
    ADD CONSTRAINT "uq_derived_fin_metrics" UNIQUE ("company_id", "fiscal_year");



ALTER TABLE ONLY "public"."dividend_metrics"
    ADD CONSTRAINT "uq_dividend_metrics_company_year" UNIQUE ("company_id", "fiscal_year");



ALTER TABLE ONLY "public"."earnings"
    ADD CONSTRAINT "uq_earnings_company_fiscal" UNIQUE ("company_id", "fiscal_year", "fiscal_quarter");



ALTER TABLE ONLY "public"."financial_ratios"
    ADD CONSTRAINT "uq_financial_ratios_company_fiscal" UNIQUE ("company_id", "fiscal_year", "fiscal_quarter");



ALTER TABLE ONLY "public"."group_metric_stats"
    ADD CONSTRAINT "uq_group_metric" UNIQUE ("group_type", "group_key", "metric_id");



ALTER TABLE ONLY "public"."income_statements"
    ADD CONSTRAINT "uq_income_statements_company_fiscal" UNIQUE ("company_id", "fiscal_year", "fiscal_quarter");



ALTER TABLE ONLY "public"."moat_ai_narratives"
    ADD CONSTRAINT "uq_moat_ai_company" UNIQUE ("company_id");



ALTER TABLE ONLY "public"."moat_analysis"
    ADD CONSTRAINT "uq_moat_analysis_company" UNIQUE ("company_id");



ALTER TABLE ONLY "public"."moat_keyword_evidence"
    ADD CONSTRAINT "uq_moat_keyword_evidence" UNIQUE ("company_id", "filing_date", "section", "keyword", "snippet");



ALTER TABLE ONLY "public"."portfolio_holding_lots"
    ADD CONSTRAINT "uq_portfolio_holding_lot" UNIQUE ("account_id", "security_id");



ALTER TABLE ONLY "public"."securities"
    ADD CONSTRAINT "uq_securities_listing" UNIQUE ("symbol", "exchange", "kind", "currency", "provider_symbol");



ALTER TABLE ONLY "public"."users"
    ADD CONSTRAINT "users_email_key" UNIQUE ("email");



ALTER TABLE ONLY "public"."users"
    ADD CONSTRAINT "users_firebase_uid_key" UNIQUE ("auth_id");



ALTER TABLE ONLY "public"."users"
    ADD CONSTRAINT "users_pkey" PRIMARY KEY ("user_id");



ALTER TABLE ONLY "public"."valuation_diagnostics"
    ADD CONSTRAINT "valuation_diagnostics_pkey" PRIMARY KEY ("diag_id");



ALTER TABLE ONLY "public"."valuation_method_defaults"
    ADD CONSTRAINT "valuation_method_defaults_pkey" PRIMARY KEY ("method");



ALTER TABLE ONLY "public"."valuation_runs"
    ADD CONSTRAINT "valuation_runs_pkey" PRIMARY KEY ("valuation_run_id");



ALTER TABLE ONLY "public"."watchlist_items"
    ADD CONSTRAINT "watchlist_items_pkey" PRIMARY KEY ("watchlist_item_id");



ALTER TABLE ONLY "public"."watchlists"
    ADD CONSTRAINT "watchlists_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."worker_heartbeats"
    ADD CONSTRAINT "worker_heartbeats_pkey" PRIMARY KEY ("worker_id");



CREATE UNIQUE INDEX "idx_active_jobs_dedupe" ON "public"."jobs" USING "btree" ("dedupe_key") WHERE ("status" = ANY (ARRAY['pending'::"text", 'running'::"text"]));



CREATE INDEX "idx_analyst_eps_company_year" ON "public"."analyst_eps_estimates" USING "btree" ("company_id", "fiscal_year");



CREATE INDEX "idx_balance_sheets_company_id" ON "public"."balance_sheets" USING "btree" ("company_id");



CREATE INDEX "idx_balance_sheets_data_source" ON "public"."balance_sheets" USING "btree" ("data_source");



CREATE INDEX "idx_balance_sheets_fiscal_year" ON "public"."balance_sheets" USING "btree" ("fiscal_year");



CREATE INDEX "idx_balance_sheets_low_confidence" ON "public"."balance_sheets" USING "btree" ("confidence_score") WHERE ("confidence_score" < (0.8)::double precision);



CREATE INDEX "idx_benchmark_series_lookup" ON "public"."benchmark_series" USING "btree" ("account_key", "symbol", "series_date");



CREATE INDEX "idx_cash_flow_statements_data_source" ON "public"."cash_flow_statements" USING "btree" ("data_source");



CREATE INDEX "idx_cash_flows_company_id" ON "public"."cash_flow_statements" USING "btree" ("company_id");



CREATE INDEX "idx_cash_flows_fiscal_year" ON "public"."cash_flow_statements" USING "btree" ("fiscal_year");



CREATE INDEX "idx_companies_data_completeness_status" ON "public"."companies" USING "btree" ("data_completeness_status");



CREATE INDEX "idx_companies_exchange" ON "public"."companies" USING "btree" ("exchange");



CREATE INDEX "idx_companies_industry" ON "public"."companies" USING "btree" ("industry");



CREATE INDEX "idx_companies_next_earnings_date" ON "public"."companies" USING "btree" ("next_earnings_date");



CREATE INDEX "idx_companies_next_earnings_with_status" ON "public"."companies" USING "btree" ("next_earnings_date", "data_completeness_status") WHERE ("next_earnings_date" IS NOT NULL);



CREATE INDEX "idx_companies_sector" ON "public"."companies" USING "btree" ("sector");



CREATE INDEX "idx_company_summary_company_date" ON "public"."company_summary" USING "btree" ("company_id", "snapshot_date" DESC);



CREATE INDEX "idx_data_conflicts_company" ON "public"."data_conflicts" USING "btree" ("company_id", "detected_at" DESC);



CREATE INDEX "idx_data_conflicts_percent_diff" ON "public"."data_conflicts" USING "btree" ("percent_diff" DESC);



CREATE INDEX "idx_data_conflicts_resolved_at" ON "public"."data_conflicts" USING "btree" ("resolved_at") WHERE ("resolved" = true);



CREATE INDEX "idx_data_conflicts_unresolved" ON "public"."data_conflicts" USING "btree" ("resolved", "detected_at" DESC) WHERE ("resolved" = false);



CREATE INDEX "idx_dfm_company_year" ON "public"."derived_financial_metrics" USING "btree" ("company_id", "fiscal_year" DESC);



CREATE INDEX "idx_dfm_roe" ON "public"."derived_financial_metrics" USING "btree" ("roe") WHERE ("roe" IS NOT NULL);



CREATE INDEX "idx_dfm_roic" ON "public"."derived_financial_metrics" USING "btree" ("roic") WHERE ("roic" IS NOT NULL);



CREATE INDEX "idx_div_hist_comp_exdate_desc" ON "public"."dividend_history" USING "btree" ("company_id", "ex_dividend_date" DESC);



CREATE INDEX "idx_div_hist_payment_date" ON "public"."dividend_history" USING "btree" ("payment_date" DESC);



CREATE INDEX "idx_dividend_history_data_source" ON "public"."dividend_history" USING "btree" ("data_source");



CREATE INDEX "idx_dqe_company_time" ON "public"."data_quality_events" USING "btree" ("company_id", "detected_at" DESC);



CREATE INDEX "idx_dqe_scope_metric" ON "public"."data_quality_events" USING "btree" ("scope", "metric");



CREATE INDEX "idx_dqe_severity" ON "public"."data_quality_events" USING "btree" ("severity");



CREATE INDEX "idx_earnings_announcement_date" ON "public"."earnings" USING "btree" ("announcement_date" DESC);



CREATE INDEX "idx_earnings_company_id" ON "public"."earnings" USING "btree" ("company_id");



CREATE INDEX "idx_earnings_company_year_quarter" ON "public"."earnings" USING "btree" ("company_id", "fiscal_year" DESC, "fiscal_quarter" DESC);



CREATE INDEX "idx_earnings_data_source" ON "public"."earnings" USING "btree" ("data_source");



CREATE INDEX "idx_earnings_eps_surprise" ON "public"."earnings" USING "btree" ("eps_surprise_percent") WHERE ("eps_surprise_percent" IS NOT NULL);



CREATE INDEX "idx_earnings_forecast_company_date" ON "public"."earnings_forecast" USING "btree" ("company_id", "report_date" DESC);



CREATE INDEX "idx_event_sequence_aggregate" ON "public"."event_sequence" USING "btree" ("aggregate_id", "seq_id");



CREATE INDEX "idx_event_sequence_created" ON "public"."event_sequence" USING "btree" ("created_at");



CREATE INDEX "idx_exchange_rates_lookup" ON "public"."exchange_rates" USING "btree" ("base_currency", "target_currency", "rate_date" DESC);



CREATE INDEX "idx_financial_ratios_company_id" ON "public"."financial_ratios" USING "btree" ("company_id");



CREATE INDEX "idx_financial_ratios_fiscal_year" ON "public"."financial_ratios" USING "btree" ("fiscal_year");



CREATE INDEX "idx_freshness_snapshot_domain_asof" ON "public"."freshness_snapshot" USING "btree" ("domain", "as_of" DESC);



CREATE INDEX "idx_group_metric_stats_lookup" ON "public"."group_metric_stats" USING "btree" ("group_type", "group_key", "metric_id");



CREATE INDEX "idx_holding_lots_security_id" ON "public"."portfolio_holding_lots" USING "btree" ("security_id");



CREATE INDEX "idx_income_statements_company_id" ON "public"."income_statements" USING "btree" ("company_id");



CREATE INDEX "idx_income_statements_data_source" ON "public"."income_statements" USING "btree" ("data_source");



CREATE INDEX "idx_income_statements_fiscal_year" ON "public"."income_statements" USING "btree" ("fiscal_year");



CREATE INDEX "idx_inst_holdings_company" ON "public"."institutional_holdings" USING "btree" ("company_id");



CREATE INDEX "idx_inst_holdings_investor" ON "public"."institutional_holdings" USING "btree" ("investor_id");



CREATE INDEX "idx_inst_holdings_quarter" ON "public"."institutional_holdings" USING "btree" ("quarter_end_date" DESC);



CREATE INDEX "idx_institutional_investors_super" ON "public"."institutional_investors" USING "btree" ("is_super_investor") WHERE ("is_super_investor" = true);



CREATE INDEX "idx_jobs_claim" ON "public"."jobs" USING "btree" ("status", "priority" DESC, "available_at") WHERE ("status" = 'pending'::"text");



CREATE INDEX "idx_moat_ai_symbol" ON "public"."moat_ai_narratives" USING "btree" ("symbol");



CREATE INDEX "idx_moat_analysis_computed_at" ON "public"."moat_analysis" USING "btree" ("computed_at" DESC);



CREATE INDEX "idx_moat_analysis_symbol" ON "public"."moat_analysis" USING "btree" ("symbol");



CREATE INDEX "idx_moat_evidence_company" ON "public"."moat_keyword_evidence" USING "btree" ("company_id");



CREATE INDEX "idx_moat_evidence_keyword_group" ON "public"."moat_keyword_evidence" USING "btree" ("keyword_group");



CREATE INDEX "idx_portfolio_dividends_account_id" ON "public"."portfolio_dividends" USING "btree" ("account_id");



CREATE INDEX "idx_portfolio_dividends_account_year" ON "public"."portfolio_dividends" USING "btree" ("account_id", "fiscal_year");



CREATE INDEX "idx_portfolio_events_aggregate" ON "public"."portfolio_events" USING "btree" ("aggregate_type", "aggregate_id");



CREATE INDEX "idx_portfolio_events_created" ON "public"."portfolio_events" USING "btree" ("created_at" DESC);



CREATE INDEX "idx_portfolio_events_type" ON "public"."portfolio_events" USING "btree" ("event_type");



CREATE INDEX "idx_portfolio_holdings_account_id" ON "public"."portfolio_holdings" USING "btree" ("account_id");



CREATE INDEX "idx_portfolio_holdings_company_id" ON "public"."portfolio_holdings" USING "btree" ("company_id");



CREATE INDEX "idx_portfolio_holdings_security_id" ON "public"."portfolio_holdings" USING "btree" ("security_id");



CREATE INDEX "idx_portfolio_transactions_account_id" ON "public"."portfolio_transactions" USING "btree" ("account_id");



CREATE INDEX "idx_portfolio_transactions_company_id" ON "public"."portfolio_transactions" USING "btree" ("company_id");



CREATE INDEX "idx_portfolio_transactions_date" ON "public"."portfolio_transactions" USING "btree" ("transaction_date");



CREATE INDEX "idx_portfolio_value_series_lookup" ON "public"."portfolio_value_series" USING "btree" ("account_key", "series_date");



CREATE INDEX "idx_price_history_company_date" ON "public"."price_history" USING "btree" ("company_id", "price_date" DESC);



CREATE INDEX "idx_price_history_company_date_desc" ON "public"."price_history" USING "btree" ("company_id", "price_date" DESC);



CREATE INDEX "idx_price_sources_company_exchange" ON "public"."price_sources" USING "btree" ("company_id", "exchange");



CREATE INDEX "idx_quotes_last_updated" ON "public"."quotes" USING "btree" ("last_updated");



CREATE INDEX "idx_revenue_forecast_company_date" ON "public"."revenue_forecast" USING "btree" ("company_id", "report_date" DESC);



CREATE INDEX "idx_risk_narratives_company" ON "public"."risk_ai_narratives" USING "btree" ("company_id");



CREATE INDEX "idx_run_history_scheduler" ON "public"."scheduler_run_history" USING "btree" ("scheduler_name", "planned_at" DESC);



CREATE INDEX "idx_scheduler_locks_company_id" ON "public"."scheduler_locks" USING "btree" ("company_id");



CREATE INDEX "idx_scheduler_locks_expires_at" ON "public"."scheduler_locks" USING "btree" ("expires_at");



CREATE INDEX "idx_sector_industry_date" ON "public"."industry_multiples" USING "btree" ("sector", "industry", "calculation_date");



CREATE INDEX "idx_securities_company_id" ON "public"."securities" USING "btree" ("company_id");



CREATE INDEX "idx_securities_underlying" ON "public"."securities" USING "btree" ("underlying_security_id");



CREATE INDEX "idx_security_master_symbol" ON "public"."security_master" USING "btree" ("symbol");



CREATE INDEX "idx_snapshots_account_date" ON "public"."portfolio_snapshots" USING "btree" ("account_id", "snapshot_date" DESC);



CREATE UNIQUE INDEX "idx_snapshots_account_date_unique" ON "public"."portfolio_snapshots" USING "btree" ("account_id", "snapshot_date");



CREATE INDEX "idx_snapshots_quality" ON "public"."portfolio_snapshots" USING "btree" ("data_quality_flag") WHERE ("data_quality_flag" <> 'OK'::"text");



CREATE INDEX "idx_splits_company_date" ON "public"."splits" USING "btree" ("company_id", "report_date" DESC);



CREATE INDEX "idx_upcoming_events_company" ON "public"."upcoming_dividend_events" USING "btree" ("company_id");



CREATE INDEX "idx_upcoming_events_date" ON "public"."upcoming_dividend_events" USING "btree" ("ex_dividend_date");



CREATE INDEX "idx_users_timezone" ON "public"."users" USING "btree" ("timezone");



CREATE INDEX "idx_valuation_diagnostics_company_method" ON "public"."valuation_diagnostics" USING "btree" ("company_id", "method", "created_at" DESC);



CREATE INDEX "idx_valuation_runs_company_method_date" ON "public"."valuation_runs" USING "btree" ("company_id", "method", "run_at" DESC);



CREATE INDEX "idx_watchlist_items_company_id" ON "public"."watchlist_items" USING "btree" ("company_id");



CREATE INDEX "idx_watchlist_items_position" ON "public"."watchlist_items" USING "btree" ("watchlist_id", "position");



CREATE INDEX "idx_watchlist_items_security_id" ON "public"."watchlist_items" USING "btree" ("security_id");



CREATE INDEX "idx_watchlist_items_watchlist_id" ON "public"."watchlist_items" USING "btree" ("watchlist_id");



CREATE INDEX "idx_watchlists_user_id" ON "public"."watchlists" USING "btree" ("user_id");



CREATE UNIQUE INDEX "unique_default_watchlist_per_user" ON "public"."watchlists" USING "btree" ("user_id") WHERE ("is_default" = true);



CREATE UNIQUE INDEX "unique_dividend_per_company_exdate" ON "public"."dividend_history" USING "btree" ("company_id", "ex_dividend_date");



CREATE UNIQUE INDEX "uq_portfolio_events_idempotency" ON "public"."portfolio_events" USING "btree" ("idempotency_key") WHERE ("idempotency_key" IS NOT NULL);



CREATE UNIQUE INDEX "uq_transaction_fingerprint" ON "public"."portfolio_transactions" USING "btree" ("account_id", "transaction_date", "symbol", "quantity", "net_cash_amount") WHERE ("symbol" IS NOT NULL);



CREATE OR REPLACE TRIGGER "tr_cdr_ratio_must_be_registered" BEFORE INSERT OR UPDATE ON "public"."companies" FOR EACH ROW EXECUTE FUNCTION "public"."cdr_ratio_must_be_registered"();



CREATE OR REPLACE TRIGGER "tr_checkpoint_cannot_predate_capture" BEFORE INSERT OR UPDATE ON "public"."portfolio_events" FOR EACH ROW EXECUTE FUNCTION "public"."checkpoint_cannot_predate_capture"();



CREATE OR REPLACE TRIGGER "tr_update_companies_at" BEFORE UPDATE ON "public"."companies" FOR EACH ROW EXECUTE FUNCTION "public"."update_updated_at_column"();



CREATE OR REPLACE TRIGGER "trg_portfolio_events_after_insert" AFTER INSERT ON "public"."portfolio_events" FOR EACH ROW EXECUTE FUNCTION "public"."event_insert_sequence_trigger"();



CREATE OR REPLACE TRIGGER "trigger_watchlist_items_updated_at" BEFORE UPDATE ON "public"."watchlist_items" FOR EACH ROW EXECUTE FUNCTION "public"."update_watchlists_updated_at"();



CREATE OR REPLACE TRIGGER "trigger_watchlists_updated_at" BEFORE UPDATE ON "public"."watchlists" FOR EACH ROW EXECUTE FUNCTION "public"."update_watchlists_updated_at"();



CREATE OR REPLACE TRIGGER "update_balance_sheets_updated_at" BEFORE UPDATE ON "public"."balance_sheets" FOR EACH ROW EXECUTE FUNCTION "public"."update_updated_at_column"();



CREATE OR REPLACE TRIGGER "update_cash_flow_updated_at" BEFORE UPDATE ON "public"."cash_flow_statements" FOR EACH ROW EXECUTE FUNCTION "public"."update_updated_at_column"();



CREATE OR REPLACE TRIGGER "update_dividend_history_updated_at" BEFORE UPDATE ON "public"."dividend_history" FOR EACH ROW EXECUTE FUNCTION "public"."update_updated_at_column"();



CREATE OR REPLACE TRIGGER "update_earnings_updated_at" BEFORE UPDATE ON "public"."earnings" FOR EACH ROW EXECUTE FUNCTION "public"."update_updated_at_column"();



CREATE OR REPLACE TRIGGER "update_income_statements_updated_at" BEFORE UPDATE ON "public"."income_statements" FOR EACH ROW EXECUTE FUNCTION "public"."update_updated_at_column"();



ALTER TABLE ONLY "public"."analyst_eps_estimates"
    ADD CONSTRAINT "analyst_eps_estimates_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."balance_sheets"
    ADD CONSTRAINT "balance_sheets_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."benchmark_config"
    ADD CONSTRAINT "benchmark_config_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE SET NULL;



ALTER TABLE ONLY "public"."cash_flow_statements"
    ADD CONSTRAINT "cash_flow_statements_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."companies"
    ADD CONSTRAINT "companies_currency_fkey" FOREIGN KEY ("currency") REFERENCES "public"."currencies"("code");



ALTER TABLE ONLY "public"."company_summary"
    ADD CONSTRAINT "company_summary_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."company_valuation_overrides"
    ADD CONSTRAINT "company_valuation_overrides_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."current_market_data"
    ADD CONSTRAINT "current_market_data_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."data_quality_events"
    ADD CONSTRAINT "data_quality_events_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."derived_financial_metrics"
    ADD CONSTRAINT "derived_financial_metrics_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."dividend_history"
    ADD CONSTRAINT "dividend_history_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."earnings"
    ADD CONSTRAINT "earnings_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."earnings_forecast"
    ADD CONSTRAINT "earnings_forecast_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."event_sequence"
    ADD CONSTRAINT "event_sequence_event_id_fkey" FOREIGN KEY ("event_id") REFERENCES "public"."portfolio_events"("id");



ALTER TABLE ONLY "public"."financial_ratios"
    ADD CONSTRAINT "financial_ratios_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."accounts"
    ADD CONSTRAINT "fk_accounts_user" FOREIGN KEY ("user_id") REFERENCES "public"."users"("user_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."data_conflicts"
    ADD CONSTRAINT "fk_data_conflicts_company" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."portfolio_accounts"
    ADD CONSTRAINT "fk_portfolio_accounts_brokerage" FOREIGN KEY ("brokerage_id") REFERENCES "public"."portfolio_brokerages"("brokerage_id");



ALTER TABLE ONLY "public"."portfolio_accounts"
    ADD CONSTRAINT "fk_portfolio_accounts_user" FOREIGN KEY ("user_id") REFERENCES "public"."users"("user_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."portfolio_cash_activity"
    ADD CONSTRAINT "fk_portfolio_cash_activity_account" FOREIGN KEY ("account_id") REFERENCES "public"."portfolio_accounts"("account_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."portfolio_dividends"
    ADD CONSTRAINT "fk_portfolio_dividends_account" FOREIGN KEY ("account_id") REFERENCES "public"."portfolio_accounts"("account_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."portfolio_holdings"
    ADD CONSTRAINT "fk_portfolio_holdings_account" FOREIGN KEY ("account_id") REFERENCES "public"."portfolio_accounts"("account_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."portfolio_holdings"
    ADD CONSTRAINT "fk_portfolio_holdings_company" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."portfolio_import_history"
    ADD CONSTRAINT "fk_portfolio_import_brokerage" FOREIGN KEY ("brokerage_id") REFERENCES "public"."portfolio_brokerages"("brokerage_id");



ALTER TABLE ONLY "public"."portfolio_import_history"
    ADD CONSTRAINT "fk_portfolio_import_user" FOREIGN KEY ("user_id") REFERENCES "public"."users"("user_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."portfolio_performance"
    ADD CONSTRAINT "fk_portfolio_performance_account" FOREIGN KEY ("account_id") REFERENCES "public"."portfolio_accounts"("account_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."portfolio_snapshots"
    ADD CONSTRAINT "fk_portfolio_snapshots_account" FOREIGN KEY ("account_id") REFERENCES "public"."portfolio_accounts"("account_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."portfolio_transactions"
    ADD CONSTRAINT "fk_portfolio_transactions_account" FOREIGN KEY ("account_id") REFERENCES "public"."portfolio_accounts"("account_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."scheduler_locks"
    ADD CONSTRAINT "fk_scheduler_locks_company" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."users"
    ADD CONSTRAINT "fk_users_currency" FOREIGN KEY ("preferred_currency") REFERENCES "public"."currencies"("code");



ALTER TABLE ONLY "public"."income_statements"
    ADD CONSTRAINT "income_statements_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."institutional_holdings"
    ADD CONSTRAINT "institutional_holdings_company_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."institutional_holdings"
    ADD CONSTRAINT "institutional_holdings_investor_fkey" FOREIGN KEY ("investor_id") REFERENCES "public"."institutional_investors"("investor_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."intrinsic_value_analysis"
    ADD CONSTRAINT "intrinsic_value_analysis_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."job_attempts"
    ADD CONSTRAINT "job_attempts_job_id_fkey" FOREIGN KEY ("job_id") REFERENCES "public"."jobs"("id");



ALTER TABLE ONLY "public"."moat_ai_narratives"
    ADD CONSTRAINT "moat_ai_narratives_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."moat_analysis"
    ADD CONSTRAINT "moat_analysis_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."moat_keyword_evidence"
    ADD CONSTRAINT "moat_keyword_evidence_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."portfolio_holding_lots"
    ADD CONSTRAINT "portfolio_holding_lots_security_id_fkey" FOREIGN KEY ("security_id") REFERENCES "public"."securities"("security_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."price_history"
    ADD CONSTRAINT "price_history_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."price_source_preferences"
    ADD CONSTRAINT "price_source_preferences_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id");



ALTER TABLE ONLY "public"."price_sources"
    ADD CONSTRAINT "price_sources_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id");



ALTER TABLE ONLY "public"."quotes"
    ADD CONSTRAINT "quotes_security_id_fkey" FOREIGN KEY ("security_id") REFERENCES "public"."securities"("security_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."revenue_forecast"
    ADD CONSTRAINT "revenue_forecast_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."risk_ai_narratives"
    ADD CONSTRAINT "risk_ai_narratives_company_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."securities"
    ADD CONSTRAINT "securities_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."securities"
    ADD CONSTRAINT "securities_underlying_security_id_fkey" FOREIGN KEY ("underlying_security_id") REFERENCES "public"."securities"("security_id") ON DELETE SET NULL;



ALTER TABLE ONLY "public"."security_master"
    ADD CONSTRAINT "security_master_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."splits"
    ADD CONSTRAINT "splits_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."upcoming_dividend_events"
    ADD CONSTRAINT "upcoming_dividend_events_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id");



ALTER TABLE ONLY "public"."valuation_diagnostics"
    ADD CONSTRAINT "valuation_diagnostics_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."valuation_runs"
    ADD CONSTRAINT "valuation_runs_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."valuation_runs"
    ADD CONSTRAINT "valuation_runs_run_by_user_id_fkey" FOREIGN KEY ("run_by_user_id") REFERENCES "public"."users"("user_id");



ALTER TABLE ONLY "public"."watchlist_items"
    ADD CONSTRAINT "watchlist_items_company_id_fkey" FOREIGN KEY ("company_id") REFERENCES "public"."companies"("company_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."watchlist_items"
    ADD CONSTRAINT "watchlist_items_security_id_fkey" FOREIGN KEY ("security_id") REFERENCES "public"."securities"("security_id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."watchlist_items"
    ADD CONSTRAINT "watchlist_items_watchlist_id_fkey" FOREIGN KEY ("watchlist_id") REFERENCES "public"."watchlists"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."watchlists"
    ADD CONSTRAINT "watchlists_user_id_fkey" FOREIGN KEY ("user_id") REFERENCES "public"."users"("user_id") ON DELETE CASCADE;



CREATE POLICY "authenticated can read benchmark_series" ON "public"."benchmark_series" FOR SELECT USING (("auth"."role"() = ANY (ARRAY['authenticated'::"text", 'service_role'::"text"])));



CREATE POLICY "authenticated can read exchange_rates" ON "public"."exchange_rates" FOR SELECT USING (("auth"."role"() = ANY (ARRAY['authenticated'::"text", 'service_role'::"text"])));



CREATE POLICY "authenticated can read freshness_snapshot" ON "public"."freshness_snapshot" FOR SELECT USING (("auth"."role"() = ANY (ARRAY['authenticated'::"text", 'service_role'::"text"])));



CREATE POLICY "authenticated can read portfolio_value_series" ON "public"."portfolio_value_series" FOR SELECT TO "authenticated" USING (true);



ALTER TABLE "public"."benchmark_series" ENABLE ROW LEVEL SECURITY;


ALTER TABLE "public"."exchange_rates" ENABLE ROW LEVEL SECURITY;


ALTER TABLE "public"."freshness_snapshot" ENABLE ROW LEVEL SECURITY;


ALTER TABLE "public"."portfolio_snapshots" ENABLE ROW LEVEL SECURITY;


ALTER TABLE "public"."portfolio_value_series" ENABLE ROW LEVEL SECURITY;


ALTER TABLE "public"."price_source_preferences" ENABLE ROW LEVEL SECURITY;


ALTER TABLE "public"."price_sources" ENABLE ROW LEVEL SECURITY;


CREATE POLICY "service_role can delete benchmark_series" ON "public"."benchmark_series" FOR DELETE USING (("auth"."role"() = 'service_role'::"text"));



CREATE POLICY "service_role can delete exchange_rates" ON "public"."exchange_rates" FOR DELETE USING (("auth"."role"() = 'service_role'::"text"));



CREATE POLICY "service_role can delete freshness_snapshot" ON "public"."freshness_snapshot" FOR DELETE USING (("auth"."role"() = 'service_role'::"text"));



CREATE POLICY "service_role can delete portfolio_value_series" ON "public"."portfolio_value_series" FOR DELETE TO "service_role" USING (true);



CREATE POLICY "service_role can insert benchmark_series" ON "public"."benchmark_series" FOR INSERT WITH CHECK (("auth"."role"() = 'service_role'::"text"));



CREATE POLICY "service_role can insert exchange_rates" ON "public"."exchange_rates" FOR INSERT WITH CHECK (("auth"."role"() = 'service_role'::"text"));



CREATE POLICY "service_role can insert freshness_snapshot" ON "public"."freshness_snapshot" FOR INSERT WITH CHECK (("auth"."role"() = 'service_role'::"text"));



CREATE POLICY "service_role can insert portfolio_value_series" ON "public"."portfolio_value_series" FOR INSERT TO "service_role" WITH CHECK (true);



CREATE POLICY "service_role can update benchmark_series" ON "public"."benchmark_series" FOR UPDATE USING (("auth"."role"() = 'service_role'::"text")) WITH CHECK (("auth"."role"() = 'service_role'::"text"));



CREATE POLICY "service_role can update exchange_rates" ON "public"."exchange_rates" FOR UPDATE USING (("auth"."role"() = 'service_role'::"text")) WITH CHECK (("auth"."role"() = 'service_role'::"text"));



CREATE POLICY "service_role can update freshness_snapshot" ON "public"."freshness_snapshot" FOR UPDATE USING (("auth"."role"() = 'service_role'::"text")) WITH CHECK (("auth"."role"() = 'service_role'::"text"));



CREATE POLICY "service_role can update portfolio_value_series" ON "public"."portfolio_value_series" FOR UPDATE TO "service_role" USING (true) WITH CHECK (true);



GRANT USAGE ON SCHEMA "public" TO "postgres";
GRANT USAGE ON SCHEMA "public" TO "anon";
GRANT USAGE ON SCHEMA "public" TO "authenticated";
GRANT USAGE ON SCHEMA "public" TO "service_role";



GRANT ALL ON TABLE "public"."derived_financial_metrics" TO "anon";
GRANT ALL ON TABLE "public"."derived_financial_metrics" TO "authenticated";
GRANT ALL ON TABLE "public"."derived_financial_metrics" TO "service_role";



GRANT ALL ON SEQUENCE "public"."derived_financial_metrics_metric_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."derived_financial_metrics_metric_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."derived_financial_metrics_metric_id_seq" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."_deprecated_derived_financial_metrics" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."_deprecated_derived_financial_metrics" TO "authenticated";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."_deprecated_derived_financial_metrics" TO "service_role";



GRANT ALL ON TABLE "public"."accounts" TO "anon";
GRANT ALL ON TABLE "public"."accounts" TO "authenticated";
GRANT ALL ON TABLE "public"."accounts" TO "service_role";



GRANT ALL ON SEQUENCE "public"."accounts_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."accounts_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."accounts_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."aggregation_state" TO "anon";
GRANT ALL ON TABLE "public"."aggregation_state" TO "authenticated";
GRANT ALL ON TABLE "public"."aggregation_state" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."analysis_history" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."analysis_history" TO "authenticated";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."analysis_history" TO "service_role";



GRANT ALL ON TABLE "public"."analyst_eps_estimates" TO "anon";
GRANT ALL ON TABLE "public"."analyst_eps_estimates" TO "authenticated";
GRANT ALL ON TABLE "public"."analyst_eps_estimates" TO "service_role";



GRANT ALL ON SEQUENCE "public"."analyst_eps_estimates_estimate_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."analyst_eps_estimates_estimate_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."analyst_eps_estimates_estimate_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."balance_sheets" TO "anon";
GRANT ALL ON TABLE "public"."balance_sheets" TO "authenticated";
GRANT ALL ON TABLE "public"."balance_sheets" TO "service_role";



GRANT ALL ON SEQUENCE "public"."balance_sheets_bs_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."balance_sheets_bs_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."balance_sheets_bs_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."benchmark_config" TO "anon";
GRANT ALL ON TABLE "public"."benchmark_config" TO "authenticated";
GRANT ALL ON TABLE "public"."benchmark_config" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."benchmark_series" TO "anon";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."benchmark_series" TO "authenticated";
GRANT ALL ON TABLE "public"."benchmark_series" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."benchmark_series_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."benchmark_series_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."benchmark_series_id_seq" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."business_moat_analysis_moat_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."business_moat_analysis_moat_id_seq" TO "authenticated";
GRANT UPDATE ON SEQUENCE "public"."business_moat_analysis_moat_id_seq" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."business_moat_analysis" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."business_moat_analysis" TO "authenticated";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."business_moat_analysis" TO "service_role";



GRANT ALL ON TABLE "public"."cash_flow_statements" TO "anon";
GRANT ALL ON TABLE "public"."cash_flow_statements" TO "authenticated";
GRANT ALL ON TABLE "public"."cash_flow_statements" TO "service_role";



GRANT ALL ON SEQUENCE "public"."cash_flow_statements_cf_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."cash_flow_statements_cf_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."cash_flow_statements_cf_id_seq" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."cdr_ratio_registry" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."cdr_ratio_registry" TO "authenticated";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."cdr_ratio_registry" TO "service_role";



GRANT ALL ON TABLE "public"."companies" TO "anon";
GRANT ALL ON TABLE "public"."companies" TO "authenticated";
GRANT ALL ON TABLE "public"."companies" TO "service_role";



GRANT ALL ON SEQUENCE "public"."companies_company_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."companies_company_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."companies_company_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."company_refresh_requests" TO "anon";
GRANT ALL ON TABLE "public"."company_refresh_requests" TO "authenticated";
GRANT ALL ON TABLE "public"."company_refresh_requests" TO "service_role";



GRANT ALL ON TABLE "public"."company_summary" TO "anon";
GRANT ALL ON TABLE "public"."company_summary" TO "authenticated";
GRANT ALL ON TABLE "public"."company_summary" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."company_summary_summary_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."company_summary_summary_id_seq" TO "authenticated";
GRANT UPDATE ON SEQUENCE "public"."company_summary_summary_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."company_valuation_overrides" TO "anon";
GRANT ALL ON TABLE "public"."company_valuation_overrides" TO "authenticated";
GRANT ALL ON TABLE "public"."company_valuation_overrides" TO "service_role";



GRANT ALL ON TABLE "public"."currencies" TO "anon";
GRANT ALL ON TABLE "public"."currencies" TO "authenticated";
GRANT ALL ON TABLE "public"."currencies" TO "service_role";



GRANT ALL ON TABLE "public"."current_market_data" TO "anon";
GRANT ALL ON TABLE "public"."current_market_data" TO "authenticated";
GRANT ALL ON TABLE "public"."current_market_data" TO "service_role";



GRANT ALL ON TABLE "public"."data_conflicts" TO "anon";
GRANT ALL ON TABLE "public"."data_conflicts" TO "authenticated";
GRANT ALL ON TABLE "public"."data_conflicts" TO "service_role";



GRANT ALL ON SEQUENCE "public"."data_conflicts_conflict_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."data_conflicts_conflict_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."data_conflicts_conflict_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."data_quality_events" TO "anon";
GRANT ALL ON TABLE "public"."data_quality_events" TO "authenticated";
GRANT ALL ON TABLE "public"."data_quality_events" TO "service_role";



GRANT ALL ON SEQUENCE "public"."data_quality_events_event_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."data_quality_events_event_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."data_quality_events_event_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."dcf_valuations" TO "anon";
GRANT ALL ON TABLE "public"."dcf_valuations" TO "authenticated";
GRANT ALL ON TABLE "public"."dcf_valuations" TO "service_role";



GRANT ALL ON SEQUENCE "public"."dcf_valuations_dcf_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."dcf_valuations_dcf_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."dcf_valuations_dcf_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."ddm_valuations" TO "anon";
GRANT ALL ON TABLE "public"."ddm_valuations" TO "authenticated";
GRANT ALL ON TABLE "public"."ddm_valuations" TO "service_role";



GRANT ALL ON SEQUENCE "public"."ddm_valuations_ddm_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."ddm_valuations_ddm_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."ddm_valuations_ddm_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."dividend_history" TO "anon";
GRANT ALL ON TABLE "public"."dividend_history" TO "authenticated";
GRANT ALL ON TABLE "public"."dividend_history" TO "service_role";



GRANT ALL ON SEQUENCE "public"."dividend_history_dividend_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."dividend_history_dividend_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."dividend_history_dividend_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."dividend_metrics" TO "anon";
GRANT ALL ON TABLE "public"."dividend_metrics" TO "authenticated";
GRANT ALL ON TABLE "public"."dividend_metrics" TO "service_role";



GRANT ALL ON SEQUENCE "public"."dividend_metrics_metric_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."dividend_metrics_metric_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."dividend_metrics_metric_id_seq" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."dividend_safety_analysis_safety_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."dividend_safety_analysis_safety_id_seq" TO "authenticated";
GRANT UPDATE ON SEQUENCE "public"."dividend_safety_analysis_safety_id_seq" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."dividend_safety_analysis" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."dividend_safety_analysis" TO "authenticated";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."dividend_safety_analysis" TO "service_role";



GRANT ALL ON TABLE "public"."earnings" TO "anon";
GRANT ALL ON TABLE "public"."earnings" TO "authenticated";
GRANT ALL ON TABLE "public"."earnings" TO "service_role";



GRANT ALL ON SEQUENCE "public"."earnings_earnings_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."earnings_earnings_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."earnings_earnings_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."earnings_forecast" TO "anon";
GRANT ALL ON TABLE "public"."earnings_forecast" TO "authenticated";
GRANT ALL ON TABLE "public"."earnings_forecast" TO "service_role";



GRANT ALL ON TABLE "public"."event_sequence" TO "anon";
GRANT ALL ON TABLE "public"."event_sequence" TO "authenticated";
GRANT ALL ON TABLE "public"."event_sequence" TO "service_role";



GRANT ALL ON SEQUENCE "public"."event_sequence_seq_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."event_sequence_seq_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."event_sequence_seq_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."exchange_rates" TO "anon";
GRANT ALL ON TABLE "public"."exchange_rates" TO "authenticated";
GRANT ALL ON TABLE "public"."exchange_rates" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."exchange_rates_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."exchange_rates_id_seq" TO "authenticated";
GRANT UPDATE ON SEQUENCE "public"."exchange_rates_id_seq" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."financial_health_analysis_health_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."financial_health_analysis_health_id_seq" TO "authenticated";
GRANT UPDATE ON SEQUENCE "public"."financial_health_analysis_health_id_seq" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."financial_health_analysis" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."financial_health_analysis" TO "authenticated";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."financial_health_analysis" TO "service_role";



GRANT ALL ON TABLE "public"."financial_ratios" TO "anon";
GRANT ALL ON TABLE "public"."financial_ratios" TO "authenticated";
GRANT ALL ON TABLE "public"."financial_ratios" TO "service_role";



GRANT ALL ON SEQUENCE "public"."financial_ratios_ratio_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."financial_ratios_ratio_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."financial_ratios_ratio_id_seq" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."freshness_snapshot" TO "anon";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."freshness_snapshot" TO "authenticated";
GRANT ALL ON TABLE "public"."freshness_snapshot" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."freshness_snapshot_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."freshness_snapshot_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."freshness_snapshot_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."fx_rate_history" TO "anon";
GRANT ALL ON TABLE "public"."fx_rate_history" TO "authenticated";
GRANT ALL ON TABLE "public"."fx_rate_history" TO "service_role";



GRANT ALL ON TABLE "public"."group_metric_stats" TO "anon";
GRANT ALL ON TABLE "public"."group_metric_stats" TO "authenticated";
GRANT ALL ON TABLE "public"."group_metric_stats" TO "service_role";



GRANT ALL ON SEQUENCE "public"."group_metric_stats_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."group_metric_stats_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."group_metric_stats_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."income_statements" TO "anon";
GRANT ALL ON TABLE "public"."income_statements" TO "authenticated";
GRANT ALL ON TABLE "public"."income_statements" TO "service_role";



GRANT ALL ON SEQUENCE "public"."income_statements_is_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."income_statements_is_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."income_statements_is_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."industry_multiples" TO "anon";
GRANT ALL ON TABLE "public"."industry_multiples" TO "authenticated";
GRANT ALL ON TABLE "public"."industry_multiples" TO "service_role";



GRANT ALL ON SEQUENCE "public"."industry_multiples_industry_multiple_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."industry_multiples_industry_multiple_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."industry_multiples_industry_multiple_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."institutional_holdings" TO "anon";
GRANT ALL ON TABLE "public"."institutional_holdings" TO "authenticated";
GRANT ALL ON TABLE "public"."institutional_holdings" TO "service_role";



GRANT ALL ON SEQUENCE "public"."institutional_holdings_holding_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."institutional_holdings_holding_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."institutional_holdings_holding_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."institutional_investors" TO "anon";
GRANT ALL ON TABLE "public"."institutional_investors" TO "authenticated";
GRANT ALL ON TABLE "public"."institutional_investors" TO "service_role";



GRANT ALL ON SEQUENCE "public"."institutional_investors_investor_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."institutional_investors_investor_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."institutional_investors_investor_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."intrinsic_value_analysis" TO "anon";
GRANT ALL ON TABLE "public"."intrinsic_value_analysis" TO "authenticated";
GRANT ALL ON TABLE "public"."intrinsic_value_analysis" TO "service_role";



GRANT ALL ON SEQUENCE "public"."intrinsic_value_analysis_analysis_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."intrinsic_value_analysis_analysis_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."intrinsic_value_analysis_analysis_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."job_attempts" TO "anon";
GRANT ALL ON TABLE "public"."job_attempts" TO "authenticated";
GRANT ALL ON TABLE "public"."job_attempts" TO "service_role";



GRANT ALL ON TABLE "public"."jobs" TO "anon";
GRANT ALL ON TABLE "public"."jobs" TO "authenticated";
GRANT ALL ON TABLE "public"."jobs" TO "service_role";



GRANT ALL ON TABLE "public"."moat_ai_narratives" TO "anon";
GRANT ALL ON TABLE "public"."moat_ai_narratives" TO "authenticated";
GRANT ALL ON TABLE "public"."moat_ai_narratives" TO "service_role";



GRANT ALL ON SEQUENCE "public"."moat_ai_narratives_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."moat_ai_narratives_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."moat_ai_narratives_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."moat_analysis" TO "anon";
GRANT ALL ON TABLE "public"."moat_analysis" TO "authenticated";
GRANT ALL ON TABLE "public"."moat_analysis" TO "service_role";



GRANT ALL ON SEQUENCE "public"."moat_analysis_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."moat_analysis_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."moat_analysis_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."moat_keyword_evidence" TO "anon";
GRANT ALL ON TABLE "public"."moat_keyword_evidence" TO "authenticated";
GRANT ALL ON TABLE "public"."moat_keyword_evidence" TO "service_role";



GRANT ALL ON SEQUENCE "public"."moat_keyword_evidence_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."moat_keyword_evidence_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."moat_keyword_evidence_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."portfolio_accounts" TO "anon";
GRANT ALL ON TABLE "public"."portfolio_accounts" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_accounts" TO "service_role";



GRANT ALL ON SEQUENCE "public"."portfolio_accounts_account_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."portfolio_accounts_account_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."portfolio_accounts_account_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."portfolio_brokerages" TO "anon";
GRANT ALL ON TABLE "public"."portfolio_brokerages" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_brokerages" TO "service_role";



GRANT ALL ON SEQUENCE "public"."portfolio_brokerages_brokerage_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."portfolio_brokerages_brokerage_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."portfolio_brokerages_brokerage_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."portfolio_cash_activity" TO "anon";
GRANT ALL ON TABLE "public"."portfolio_cash_activity" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_cash_activity" TO "service_role";



GRANT ALL ON SEQUENCE "public"."portfolio_cash_activity_activity_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."portfolio_cash_activity_activity_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."portfolio_cash_activity_activity_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."portfolio_dividends" TO "anon";
GRANT ALL ON TABLE "public"."portfolio_dividends" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_dividends" TO "service_role";



GRANT ALL ON SEQUENCE "public"."portfolio_dividends_dividend_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."portfolio_dividends_dividend_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."portfolio_dividends_dividend_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."portfolio_events" TO "anon";
GRANT ALL ON TABLE "public"."portfolio_events" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_events" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."portfolio_holding_lots" TO "anon";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."portfolio_holding_lots" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_holding_lots" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."portfolio_holding_lots_lot_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."portfolio_holding_lots_lot_id_seq" TO "authenticated";
GRANT USAGE,UPDATE ON SEQUENCE "public"."portfolio_holding_lots_lot_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."portfolio_holdings" TO "anon";
GRANT ALL ON TABLE "public"."portfolio_holdings" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_holdings" TO "service_role";



GRANT ALL ON SEQUENCE "public"."portfolio_holdings_holding_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."portfolio_holdings_holding_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."portfolio_holdings_holding_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."portfolio_import_history" TO "anon";
GRANT ALL ON TABLE "public"."portfolio_import_history" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_import_history" TO "service_role";



GRANT ALL ON SEQUENCE "public"."portfolio_import_history_import_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."portfolio_import_history_import_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."portfolio_import_history_import_id_seq" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."portfolio_monthly_dividends" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."portfolio_monthly_dividends" TO "authenticated";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."portfolio_monthly_dividends" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."portfolio_performance_performance_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."portfolio_performance_performance_id_seq" TO "authenticated";
GRANT UPDATE ON SEQUENCE "public"."portfolio_performance_performance_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."portfolio_performance" TO "anon";
GRANT ALL ON TABLE "public"."portfolio_performance" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_performance" TO "service_role";



GRANT ALL ON SEQUENCE "public"."portfolio_performance_snapshot_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."portfolio_performance_snapshot_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."portfolio_performance_snapshot_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."portfolio_snapshots" TO "anon";
GRANT ALL ON TABLE "public"."portfolio_snapshots" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_snapshots" TO "service_role";



GRANT ALL ON SEQUENCE "public"."portfolio_snapshots_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."portfolio_snapshots_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."portfolio_snapshots_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."portfolio_transactions" TO "anon";
GRANT ALL ON TABLE "public"."portfolio_transactions" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_transactions" TO "service_role";



GRANT ALL ON SEQUENCE "public"."portfolio_transactions_transaction_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."portfolio_transactions_transaction_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."portfolio_transactions_transaction_id_seq" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."portfolio_user_import_history" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."portfolio_user_import_history" TO "authenticated";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."portfolio_user_import_history" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."portfolio_value_series" TO "anon";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."portfolio_value_series" TO "authenticated";
GRANT ALL ON TABLE "public"."portfolio_value_series" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."portfolio_value_series_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."portfolio_value_series_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."portfolio_value_series_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."price_history" TO "anon";
GRANT ALL ON TABLE "public"."price_history" TO "authenticated";
GRANT ALL ON TABLE "public"."price_history" TO "service_role";



GRANT ALL ON TABLE "public"."price_source_preferences" TO "anon";
GRANT ALL ON TABLE "public"."price_source_preferences" TO "authenticated";
GRANT ALL ON TABLE "public"."price_source_preferences" TO "service_role";



GRANT ALL ON SEQUENCE "public"."price_source_preferences_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."price_source_preferences_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."price_source_preferences_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."price_sources" TO "anon";
GRANT ALL ON TABLE "public"."price_sources" TO "authenticated";
GRANT ALL ON TABLE "public"."price_sources" TO "service_role";



GRANT ALL ON SEQUENCE "public"."price_sources_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."price_sources_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."price_sources_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."projection_checkpoint" TO "anon";
GRANT ALL ON TABLE "public"."projection_checkpoint" TO "authenticated";
GRANT ALL ON TABLE "public"."projection_checkpoint" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."quotes" TO "anon";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."quotes" TO "authenticated";
GRANT ALL ON TABLE "public"."quotes" TO "service_role";



GRANT ALL ON TABLE "public"."resource_locks" TO "anon";
GRANT ALL ON TABLE "public"."resource_locks" TO "authenticated";
GRANT ALL ON TABLE "public"."resource_locks" TO "service_role";



GRANT ALL ON TABLE "public"."revenue_forecast" TO "anon";
GRANT ALL ON TABLE "public"."revenue_forecast" TO "authenticated";
GRANT ALL ON TABLE "public"."revenue_forecast" TO "service_role";



GRANT ALL ON TABLE "public"."risk_ai_narratives" TO "anon";
GRANT ALL ON TABLE "public"."risk_ai_narratives" TO "authenticated";
GRANT ALL ON TABLE "public"."risk_ai_narratives" TO "service_role";



GRANT ALL ON SEQUENCE "public"."risk_ai_narratives_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."risk_ai_narratives_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."risk_ai_narratives_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."scheduler_locks" TO "anon";
GRANT ALL ON TABLE "public"."scheduler_locks" TO "authenticated";
GRANT ALL ON TABLE "public"."scheduler_locks" TO "service_role";



GRANT ALL ON TABLE "public"."scheduler_run_history" TO "anon";
GRANT ALL ON TABLE "public"."scheduler_run_history" TO "authenticated";
GRANT ALL ON TABLE "public"."scheduler_run_history" TO "service_role";



GRANT ALL ON TABLE "public"."scheduler_state" TO "anon";
GRANT ALL ON TABLE "public"."scheduler_state" TO "authenticated";
GRANT ALL ON TABLE "public"."scheduler_state" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."securities" TO "anon";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."securities" TO "authenticated";
GRANT ALL ON TABLE "public"."securities" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."securities_security_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."securities_security_id_seq" TO "authenticated";
GRANT USAGE,UPDATE ON SEQUENCE "public"."securities_security_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."security_master" TO "anon";
GRANT ALL ON TABLE "public"."security_master" TO "authenticated";
GRANT ALL ON TABLE "public"."security_master" TO "service_role";



GRANT ALL ON TABLE "public"."splits" TO "anon";
GRANT ALL ON TABLE "public"."splits" TO "authenticated";
GRANT ALL ON TABLE "public"."splits" TO "service_role";



GRANT UPDATE ON SEQUENCE "public"."splits_split_id_seq" TO "anon";
GRANT UPDATE ON SEQUENCE "public"."splits_split_id_seq" TO "authenticated";
GRANT UPDATE ON SEQUENCE "public"."splits_split_id_seq" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."super_investor_current_holdings" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."super_investor_current_holdings" TO "authenticated";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."super_investor_current_holdings" TO "service_role";



GRANT ALL ON TABLE "public"."upcoming_dividend_events" TO "anon";
GRANT ALL ON TABLE "public"."upcoming_dividend_events" TO "authenticated";
GRANT ALL ON TABLE "public"."upcoming_dividend_events" TO "service_role";



GRANT ALL ON TABLE "public"."users" TO "anon";
GRANT ALL ON TABLE "public"."users" TO "authenticated";
GRANT ALL ON TABLE "public"."users" TO "service_role";



GRANT ALL ON SEQUENCE "public"."users_user_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."users_user_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."users_user_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."valuation_runs" TO "anon";
GRANT ALL ON TABLE "public"."valuation_runs" TO "authenticated";
GRANT ALL ON TABLE "public"."valuation_runs" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_dcf_valuations" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_dcf_valuations" TO "authenticated";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_dcf_valuations" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_ddm_valuations" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_ddm_valuations" TO "authenticated";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_ddm_valuations" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_owner_earnings_valuations" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_owner_earnings_valuations" TO "authenticated";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_owner_earnings_valuations" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_residual_income_valuations" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_residual_income_valuations" TO "authenticated";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_residual_income_valuations" TO "service_role";



GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_valuation_latest_runs" TO "anon";
GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_valuation_latest_runs" TO "authenticated";
GRANT SELECT,REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLE "public"."v_valuation_latest_runs" TO "service_role";



GRANT ALL ON TABLE "public"."valuation_diagnostics" TO "anon";
GRANT ALL ON TABLE "public"."valuation_diagnostics" TO "authenticated";
GRANT ALL ON TABLE "public"."valuation_diagnostics" TO "service_role";



GRANT ALL ON SEQUENCE "public"."valuation_diagnostics_diag_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."valuation_diagnostics_diag_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."valuation_diagnostics_diag_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."valuation_method_defaults" TO "anon";
GRANT ALL ON TABLE "public"."valuation_method_defaults" TO "authenticated";
GRANT ALL ON TABLE "public"."valuation_method_defaults" TO "service_role";



GRANT ALL ON SEQUENCE "public"."valuation_runs_valuation_run_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."valuation_runs_valuation_run_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."valuation_runs_valuation_run_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."watchlist_items" TO "anon";
GRANT ALL ON TABLE "public"."watchlist_items" TO "authenticated";
GRANT ALL ON TABLE "public"."watchlist_items" TO "service_role";



GRANT ALL ON SEQUENCE "public"."watchlist_items_watchlist_item_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."watchlist_items_watchlist_item_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."watchlist_items_watchlist_item_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."watchlists" TO "anon";
GRANT ALL ON TABLE "public"."watchlists" TO "authenticated";
GRANT ALL ON TABLE "public"."watchlists" TO "service_role";



GRANT ALL ON SEQUENCE "public"."watchlists_id_seq" TO "anon";
GRANT ALL ON SEQUENCE "public"."watchlists_id_seq" TO "authenticated";
GRANT ALL ON SEQUENCE "public"."watchlists_id_seq" TO "service_role";



GRANT ALL ON TABLE "public"."worker_heartbeats" TO "anon";
GRANT ALL ON TABLE "public"."worker_heartbeats" TO "authenticated";
GRANT ALL ON TABLE "public"."worker_heartbeats" TO "service_role";



ALTER DEFAULT PRIVILEGES FOR ROLE "postgres" IN SCHEMA "public" GRANT ALL ON SEQUENCES TO "postgres";
ALTER DEFAULT PRIVILEGES FOR ROLE "postgres" IN SCHEMA "public" GRANT UPDATE ON SEQUENCES TO "anon";
ALTER DEFAULT PRIVILEGES FOR ROLE "postgres" IN SCHEMA "public" GRANT UPDATE ON SEQUENCES TO "authenticated";
ALTER DEFAULT PRIVILEGES FOR ROLE "postgres" IN SCHEMA "public" GRANT UPDATE ON SEQUENCES TO "service_role";






ALTER DEFAULT PRIVILEGES FOR ROLE "postgres" IN SCHEMA "public" GRANT ALL ON FUNCTIONS TO "postgres";






ALTER DEFAULT PRIVILEGES FOR ROLE "postgres" IN SCHEMA "public" GRANT ALL ON TABLES TO "postgres";
ALTER DEFAULT PRIVILEGES FOR ROLE "postgres" IN SCHEMA "public" GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLES TO "anon";
ALTER DEFAULT PRIVILEGES FOR ROLE "postgres" IN SCHEMA "public" GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLES TO "authenticated";
ALTER DEFAULT PRIVILEGES FOR ROLE "postgres" IN SCHEMA "public" GRANT REFERENCES,TRIGGER,TRUNCATE,MAINTAIN ON TABLES TO "service_role";







