"""BE-19 regression: holding pricing/FX/gain logic has one implementation."""

from __future__ import annotations

import inspect

import api.portfolio as portfolio_api
from application.services.holding_pricing import enrich_holdings_with_prices
from application.services.portfolio_service import PortfolioService


def test_shared_function_applies_cdr_ratio_once():
    holding = {
        "company_id": 7,
        "account_id": 1,
        "symbol": "AAPL",
        "exchange_override": "TOR",
        "quantity": 2,
        "average_cost": 100.0,
        "total_cost": 200.0,
    }

    enrich_holdings_with_prices(
        [holding],
        {7: 360.0},
        {7: 12.0},
        {1: "CAD"},
        enable_fx=False,
    )

    assert holding["current_price"] == 30.0
    assert holding["current_value"] == 60.0
    assert holding["price_currency"] == "CAD"
    assert holding["value_currency"] == "CAD"
    assert holding["unrealized_gain_loss"] == -140.0
    assert holding["unrealized_gain_loss_pct"] == -70.0


def test_service_and_api_both_call_shared_function():
    service_source = inspect.getsource(PortfolioService._enrich_holdings)
    route_sources = {
        name: inspect.getsource(getattr(portfolio_api, name))
        for name in (
            "_get_dashboard_from_prices",
            "list_accounts",
            "get_account_holdings",
            "get_all_holdings",
        )
    }

    assert "enrich_holdings_with_prices(" in service_source
    for name, source in route_sources.items():
        assert "enrich_holdings_with_prices(" in source, name
        assert "apply_cdr_adjustment(" not in source, name
        assert "_convert_holding_values(" not in source, name
