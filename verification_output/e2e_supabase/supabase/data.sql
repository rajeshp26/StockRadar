-- Deterministic, minimal data for the isolated E2E Supabase project.
-- No production holdings, user identities, or credentials are copied here.

INSERT INTO public.currencies (code, name, symbol) VALUES
  ('USD', 'US Dollar', '$'),
  ('CAD', 'Canadian Dollar', 'C$')
ON CONFLICT (code) DO NOTHING;

INSERT INTO public.cdr_ratio_registry (cdr_ratio, meaning) VALUES
  (10.00, '1 CDR = 1/10 of an underlying US share (standard Canadian CDR)')
ON CONFLICT (cdr_ratio) DO NOTHING;

INSERT INTO public.companies
  (company_id, ticker_symbol, company_name, exchange, currency, cdr_ratio,
   cdr_ratio_date, cdr_ratio_source, data_completeness_status, security_type)
VALUES
  (1001, 'AAPL', 'Apple Inc.', 'NMS', 'USD', NULL, NULL, NULL, 'CURRENT', 'stock'),
  (1002, 'MSFT', 'Microsoft Corp.', 'NMS', 'USD', NULL, NULL, NULL, 'CURRENT', 'stock'),
  (1003, 'GOOGL', 'Alphabet Inc.', 'NMS', 'USD', NULL, NULL, NULL, 'CURRENT', 'stock'),
  (1004, 'META', 'Meta Platforms Inc.', 'NMS', 'USD', 10.00, DATE '2026-01-01',
   'structural_constant', 'CURRENT', 'stock'),
  (1005, 'NVDA', 'NVIDIA Corp.', 'NMS', 'USD', NULL, NULL, NULL, 'CURRENT', 'stock')
ON CONFLICT (ticker_symbol, exchange) DO NOTHING;

INSERT INTO public.securities
  (security_id, company_id, symbol, exchange, kind, currency, provider_symbol,
   underlying_security_id, cdr_ratio, provenance)
VALUES
  (1001, 1001, 'AAPL', 'NMS', 'COMMON', 'USD', 'AAPL', NULL, NULL, 'e2e-seed'),
  (1002, 1002, 'MSFT', 'NMS', 'COMMON', 'USD', 'MSFT', NULL, NULL, 'e2e-seed'),
  (1003, 1003, 'GOOGL', 'NMS', 'COMMON', 'USD', 'GOOGL', NULL, NULL, 'e2e-seed'),
  (2833, 1004, 'META', 'NMS', 'COMMON', 'USD', 'META', NULL, NULL, 'e2e-seed'),
  (1005, 1005, 'NVDA', 'NMS', 'COMMON', 'USD', 'NVDA', NULL, NULL, 'e2e-seed'),
  (3128, 1004, 'META', 'NEO', 'CDR', 'CAD', 'META.NE', 2833, 10.00, 'e2e-seed')
ON CONFLICT (symbol, exchange, kind, currency, provider_symbol) DO NOTHING;

SELECT setval(pg_get_serial_sequence('public.securities', 'security_id'), 3128, true);
SELECT setval(pg_get_serial_sequence('public.companies', 'company_id'), 1005, true);

INSERT INTO public.quotes
  (security_id, current_price, close_price, source, is_stale)
VALUES
  (2833, 560.84, 596.22, 'e2e-seed', false),
  (3128, 29.64, 31.54, 'e2e-seed', false)
ON CONFLICT (security_id) DO NOTHING;
