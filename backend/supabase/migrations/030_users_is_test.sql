-- Test/e2e users share the production tables. An explicit flag lets batch jobs
-- (portfolio snapshots, benchmark series) skip them instead of computing and
-- storing test rows as if they were production tenants.
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS is_test boolean NOT NULL DEFAULT false;

CREATE INDEX IF NOT EXISTS idx_users_is_test ON public.users (is_test) WHERE is_test;
