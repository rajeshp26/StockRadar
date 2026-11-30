"""Domain symbol width and persisted column width must not drift apart.

Regression: normalize_symbol accepted 1-20 characters while
companies.ticker_symbol was varchar(10). A valid 18-character yfinance ticker
therefore failed at insert time with "value too long for type character varying(10)".
These checks make the schema/domain agreement executable.
"""

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND / "supabase" / "migrations" / "023_widen_companies_ticker_symbol.sql"
RESTORE_SCRIPT = BACKEND / "scripts" / "restore_all_constraints.sql"


def test_symbol_max_length_is_explicit():
    from domain.listing_identity import SYMBOL_MAX_LENGTH

    assert SYMBOL_MAX_LENGTH == 20


def test_domain_accepts_max_length_and_rejects_beyond_it():
    from domain.listing_identity import ListingIdentityError, normalize_symbol

    maximum = "A" * 20
    assert normalize_symbol(maximum.lower()) == maximum

    try:
        normalize_symbol("A" * 21)
    except ListingIdentityError:
        pass
    else:
        raise AssertionError("21-character symbol must be rejected")


def test_migration_widens_column_to_domain_maximum():
    from domain.listing_identity import SYMBOL_MAX_LENGTH

    # Ignore the ROLLBACK note, which deliberately documents the old width.
    statements = "\n".join(
        line for line in MIGRATION.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("--")
    )
    widths = re.findall(
        r"ALTER COLUMN ticker_symbol TYPE character varying\((\d+)\)", statements
    )
    assert widths, "migration 023 must widen companies.ticker_symbol"
    assert {int(width) for width in widths} == {SYMBOL_MAX_LENGTH}


def test_restore_script_uses_domain_maximum():
    from domain.listing_identity import SYMBOL_MAX_LENGTH

    text = RESTORE_SCRIPT.read_text(encoding="utf-8")
    widths = re.findall(
        r"ticker_symbol character varying\((\d+)\) NOT NULL", text
    )
    assert widths, "restore script must define companies.ticker_symbol"
    assert {int(width) for width in widths} == {SYMBOL_MAX_LENGTH}
