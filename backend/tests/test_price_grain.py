"""Regression tests for listing-grain pricing.

A quote belongs to a listing, not to an issuer. Before this change a company
that is both a US common and a Canadian CDR shared one `current_market_data`
row, so one of the two was valued from the other's price and its previous close
(`AAPL` CDR showed a change of -131 because the close came from the US listing).
"""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from application.jobs.price_ingestion_job import _primary_listing_by_company
from application.services.holding_pricing import enrich_holdings_with_prices


def _holding(**kw):
    base = {
        "holding_id": 1, "account_id": 7, "company_id": 69, "security_id": 3124,
        "symbol": "AAPL-TO", "quantity": 10, "average_cost": 40.0,
        "total_cost": 400.0, "exchange_override": "TOR",
    }
    base.update(kw)
    return base


def test_listing_quote_wins_and_ratio_is_not_applied_twice():
    holdings = [_holding()]
    enrich_holdings_with_prices(
        holdings,
        prices={69: 339.46},          # the issuer's US price
        cdr_ratios={69: 10.0},
        account_currency_map={7: "CAD"},
        enable_fx=False,
        security_quotes={3124: {"security_id": 3124, "current_price": 47.4,
                                "currency": "CAD", "source": "yfinance"}},
    )
    h = holdings[0]
    assert h["current_price"] == 47.4, "the CDR's own quote must be used"
    assert h["price_currency"] == "CAD"
    assert h["current_value"] == 474.0
    assert h["price_source"] == "yfinance"


def test_holding_without_listing_keeps_the_company_path():
    holdings = [_holding(security_id=None)]
    enrich_holdings_with_prices(
        holdings,
        prices={69: 250.0},
        cdr_ratios={69: 10.0},
        account_currency_map={7: "CAD"},
        enable_fx=False,
        security_quotes={},
    )
    # Legacy behaviour: company price with the CDR ratio applied.
    assert holdings[0]["current_price"] == 25.0


def test_two_holdings_of_one_company_get_their_own_listing_price():
    holdings = [
        _holding(holding_id=1, account_id=18, security_id=2711, symbol="AAPL",
                 quantity=5, exchange_override=None),
        _holding(holding_id=2, account_id=7, security_id=3124, symbol="AAPL-TO",
                 quantity=10, exchange_override="TOR"),
    ]
    enrich_holdings_with_prices(
        holdings,
        prices={69: 47.4},
        cdr_ratios={69: 10.0},
        account_currency_map={7: "CAD", 18: "USD"},
        enable_fx=False,
        security_quotes={
            2711: {"security_id": 2711, "current_price": 339.46, "currency": "USD", "source": "yfinance"},
            3124: {"security_id": 3124, "current_price": 47.4, "currency": "CAD", "source": "yfinance"},
        },
    )
    by_holding = {h["holding_id"]: h for h in holdings}
    assert by_holding[1]["current_price"] == 339.46
    assert by_holding[1]["price_currency"] == "USD"
    assert by_holding[2]["current_price"] == 47.4
    assert by_holding[2]["price_currency"] == "CAD"


def test_primary_listing_prefers_the_home_listing():
    entries = [
        {"company_id": 69, "provider_symbol": "AAPL.NE", "listing_kind": "CDR",
         "listing_exchange": "NEO"},
        {"company_id": 69, "provider_symbol": "AAPL", "listing_kind": "COMMON",
         "listing_exchange": "NMS"},
    ]
    primary = _primary_listing_by_company(entries)
    assert primary[69]["provider_symbol"] == "AAPL"


def test_primary_listing_falls_back_to_the_only_listing():
    entries = [
        {"company_id": 3217, "provider_symbol": "AQN.TO", "listing_kind": "COMMON",
         "listing_exchange": "TSX"},
    ]
    assert _primary_listing_by_company(entries)[3217]["provider_symbol"] == "AQN.TO"


def test_price_job_writes_one_quote_per_listing_and_one_company_slot():
    import application.jobs.price_ingestion_job as job

    entries = [
        {"company_id": 69, "security_id": 3124, "symbol": "AAPL-TO",
         "provider_symbol": "AAPL.NE", "listing_kind": "CDR",
         "listing_exchange": "NEO", "listing_currency": "CAD",
         "exchange_override": "TOR"},
        {"company_id": 69, "security_id": 2711, "symbol": "AAPL",
         "provider_symbol": "AAPL", "listing_kind": "COMMON",
         "listing_exchange": "NMS", "listing_currency": "USD",
         "exchange_override": "UNKNOWN"},
    ]
    fake_repo = MagicMock()
    fake_repo.get_all_active_symbols.return_value = entries
    fake_security_repo = MagicMock()

    async def fake_fetch(syms, exchange=None, **_kw):
        return {
            "AAPL.NE": {"price": 47.4, "open": 47.0, "high": 48.0, "low": 46.9,
                        "close": 47.78, "volume": 100, "market_state": "CLOSED", "error": None},
            "AAPL": {"price": 339.46, "open": 340.0, "high": 342.0, "low": 338.0,
                     "close": 341.43, "volume": 5000, "market_state": "CLOSED", "error": None},
        }

    with patch.object(job, "repo", fake_repo), \
         patch.object(job, "SecurityRepository", return_value=fake_security_repo), \
         patch.object(job, "_fetch_yfinance_batch", fake_fetch), \
         patch.object(job, "_update_cdr_ratios", AsyncMock()), \
         patch.object(job, "_emit_split_events", MagicMock()):
        asyncio.run(job.refresh_all_prices())

    quoted = {c.args[0] for c in fake_security_repo.upsert_quote.call_args_list}
    assert quoted == {2711, 3124}, "both listings must be quoted"

    company_writes = fake_repo.upsert_price_source.call_args_list
    assert len(company_writes) == 1, "one company slot, not one per listing"
    assert company_writes[0].kwargs["company_id"] == 69
    assert company_writes[0].kwargs["price"] == 339.46, "home listing feeds the company slot"
