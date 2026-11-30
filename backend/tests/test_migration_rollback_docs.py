"""X-20: db-reset config must be satisfiable and constraint-changing migrations
must carry an explicit rollback note (the schema is forward-only in Supabase)."""

from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
SUPABASE = BACKEND / "supabase"


def test_configured_seed_file_exists():
    """config.toml [db.seed] points at ./seed.sql; db reset must not fail on it."""
    config = (SUPABASE / "config.toml").read_text(encoding="utf-8")
    assert 'sql_paths = ["./seed.sql"]' in config
    seed = SUPABASE / "seed.sql"
    assert seed.is_file(), "supabase seed configured but missing"
    assert seed.stat().st_size > 0, "seed file should at least document why it is empty"


def test_constraint_migrations_document_rollback():
    """009 and 012 mutate constraints/NULLability; a rollback note is mandatory."""
    for name in (
        "009_cdr_ratio_integrity.sql",
        "012_enforce_snapshot_job_id_not_null.sql",
        "020_security_master.sql",
        "023_widen_companies_ticker_symbol.sql",
    ):
        text = (SUPABASE / "migrations" / name).read_text(encoding="utf-8")
        assert "-- ROLLBACK" in text, f"{name} has no rollback note"
