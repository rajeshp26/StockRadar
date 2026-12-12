"""Mapping tests against *verbatim* SnapTrade sandbox responses.

The fixtures in ``tests/fixtures/snaptrade`` are the real ``/accounts/all``,
``/accounts/{id}/positions/all``, ``/accounts/{id}/balances`` and
``/accounts/{id}/transactions`` bodies captured from the live sandbox. They are
used instead of hand-written shapes because the failure this suite guards
against is "the adapter was written against an imagined payload".

No network and no database: these are the pure mapping contract.
"""
from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest

from services.snaptrade.cash import build_cash_rows, sum_cash_rows
from services.snaptrade.mapper import (
    activity_currency,
    activity_identity,
    map_activity,
    map_position,
    resolve_unit_cost,
)
from shared.portfolio_event_payload import csv_row_fingerprint

FIXTURES = Path(__file__).parent / "fixtures" / "snaptrade"
DURABLE_KEY = "snaptrade:institution_account_id:SANDBOX001"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def individual() -> list[dict]:
    return load("INDIVIDUAL_transactions_p0.json")["data"]


@pytest.fixture(scope="module")
def ira() -> list[dict]:
    return load("IRA_transactions_p0.json")["data"]


def by_id(activities: list[dict]) -> dict[str, dict]:
    return {row["transaction_id"]: row for row in activities}


def find(activities: list[dict], type_: str, symbol: str | None = None) -> dict:
    for row in activities:
        if row["type"] != type_:
            continue
        if symbol is None or (row.get("instrument") or {}).get("symbol") == symbol:
            return row
    raise AssertionError(f"fixture has no {type_} row for {symbol!r}")


# ---------------------------------------------------------------- activities


@pytest.mark.parametrize(
    ("transaction_id", "expected"),
    [
        # BUY/SELL: cash sign from the type, quantity sign from the type.
        ("sandbox-activity-1", ("Trade", "BUY", "LONG", Decimal("-1805"), Decimal("10"))),
        ("sandbox-activity-2", ("Trade", "SELL", "LONG", Decimal("1200"), Decimal("-5"))),
        ("sandbox-activity-3", ("Dividend", "DIV", None, Decimal("12.5"), None)),
        ("sandbox-activity-15", ("Fee", "FEE", None, Decimal("-4.95"), None)),
        ("sandbox-activity-16", ("WithholdingTax", "TAX", None, Decimal("-1.88"), None)),
        ("sandbox-activity-17", ("Fee", "REBATE", None, Decimal("0.5"), None)),
        ("sandbox-activity-18", ("ReturnOfCapital", "ROC", None, Decimal("8"), None)),
        ("sandbox-activity-4", ("MoneyMovement", "CONTRIBUTION", None, Decimal("5000"), None)),
        ("sandbox-activity-9", ("Trade", "STOCK_DIVIDEND", "LONG", Decimal("0"), Decimal("0.5"))),
        ("sandbox-activity-27", ("Trade", "BUY", "LONG", Decimal("-8100"), Decimal("15"))),
    ],
)
def test_canonical_mapping_of_real_activities(individual, transaction_id, expected):
    rows, reason = map_activity(by_id(individual)[transaction_id], DURABLE_KEY)

    assert reason is None
    assert len(rows) == 1
    row = rows[0]
    assert (
        row.activity_type,
        row.activity_sub_type,
        row.direction,
        row.net_cash_amount,
        row.quantity,
    ) == expected
    assert row.currency == "USD"
    assert row.settlement_date is None


def test_reinvestment_becomes_a_dividend_and_a_purchase(individual):
    rows, reason = map_activity(find(individual, "REI", "AAPL"), DURABLE_KEY)

    assert reason is None
    dividend, purchase = rows
    assert (dividend.activity_type, dividend.net_cash_amount) == ("Dividend", Decimal("12.5"))
    assert (
        purchase.activity_type,
        purchase.direction,
        purchase.quantity,
        purchase.net_cash_amount,
    ) == ("Trade", "LONG", Decimal("0.0692"), Decimal("-12.5"))


def test_split_like_types_are_explicitly_unsupported(individual):
    for type_ in ("SPLIT", "REVERSE_SPLIT", "SPINOFF", "ADJUSTMENT"):
        rows, reason = map_activity(find(individual, type_), DURABLE_KEY)
        assert rows == []
        assert reason in {
            "handled by the market-data splits reconciler, not by transactions",
            "no replay semantics for a spinoff distribution share movement",
            "no replay semantics; surfaced as a sync warning",
        }


def test_crypto_activity_is_rejected_rather_than_becoming_a_holding(individual):
    rows, reason = map_activity(find(individual, "SELL", "ETH"), DURABLE_KEY)

    assert rows == []
    assert reason == "unsupported_instrument_kind:crypto"


def test_every_live_activity_is_mapped_or_has_a_named_reason(individual, ira):
    known_reasons = {
        "handled by the market-data splits reconciler, not by transactions",
        "no replay semantics for a spinoff distribution share movement",
        "no replay semantics for a merger share exchange",
        "no replay semantics; surfaced as a sync warning",
        "unsupported_instrument_kind:crypto",
    }
    for activity in individual + ira:
        rows, reason = map_activity(activity, DURABLE_KEY)
        if reason is None:
            assert rows, f"{activity['type']} mapped to nothing without a reason"
        else:
            assert rows == []
            assert reason in known_reasons, f"unclassified rejection: {reason}"


def test_security_activity_without_an_instrument_is_missing_symbol(individual):
    bare = copy.deepcopy(find(individual, "BUY", "AAPL"))
    bare["instrument"] = None

    assert map_activity(bare, DURABLE_KEY) == ([], "missing_symbol")


def test_missing_priced_in_is_rejected_never_defaulted_to_cad(individual):
    bare = copy.deepcopy(find(individual, "BUY", "AAPL"))
    bare["priced_in"] = None

    assert activity_currency(bare) is None
    assert map_activity(bare, DURABLE_KEY) == ([], "missing_currency")


def test_ira_transfer_semantics_use_the_real_payload(ira):
    asset_in, reason = map_activity(find(ira, "EXTERNAL_ASSET_TRANSFER_IN", "GOOGL"), DURABLE_KEY)
    assert reason is None
    assert (
        asset_in[0].activity_type,
        asset_in[0].activity_sub_type,
        asset_in[0].quantity,
        asset_in[0].net_cash_amount,
    ) == ("InternalSecurityTransfer", "TRANSFER_IN", Decimal("3"), Decimal("510"))

    asset_out, _ = map_activity(find(ira, "INTERNAL_ASSET_TRANSFER_OUT", "NVDA"), DURABLE_KEY)
    assert (asset_out[0].activity_sub_type, asset_out[0].quantity) == (
        "TRANSFER_OUT",
        Decimal("-1"),
    )

    cash_in, _ = map_activity(find(ira, "INTERNAL_CASH_TRANSFER_IN"), DURABLE_KEY)
    assert (cash_in[0].activity_type, cash_in[0].activity_sub_type) == (
        "MoneyMovement",
        "TRANSFER_IN",
    )

    cash_transfer, _ = map_activity(find(ira, "TRANSFER"), DURABLE_KEY)
    assert cash_transfer[0].activity_type == "MoneyMovement"
    assert cash_transfer[0].net_cash_amount == Decimal("1000")

    withdrawal, _ = map_activity(find(ira, "WITHDRAWAL"), DURABLE_KEY)
    assert withdrawal[0].net_cash_amount == Decimal("-500")

    merger, reason = map_activity(find(ira, "STOCK_MERGER"), DURABLE_KEY)
    assert merger == []
    assert reason == "no replay semantics for a merger share exchange"


# ------------------------------------------------------------------ identity


def test_description_and_transaction_id_are_not_identity(individual):
    activity = find(individual, "BUY", "AAPL")
    original = activity_identity(activity, DURABLE_KEY)
    restyled = copy.deepcopy(activity)
    restyled["description"] = "COMPLETELY DIFFERENT FREE TEXT"
    restyled["transaction_id"] = "regenerated-by-the-vendor"

    assert activity_identity(restyled, DURABLE_KEY) == original
    assert csv_row_fingerprint(activity_identity(restyled, DURABLE_KEY)) == (
        csv_row_fingerprint(original)
    )


def test_content_change_changes_identity(individual):
    activity = find(individual, "BUY", "AAPL")
    changed = copy.deepcopy(activity)
    changed["units"] = "11"

    assert csv_row_fingerprint(activity_identity(changed, DURABLE_KEY)) != (
        csv_row_fingerprint(activity_identity(activity, DURABLE_KEY))
    )


def test_identity_is_derived_from_the_durable_account_key(individual):
    activity = find(individual, "BUY", "AAPL")

    legacy_a = csv_row_fingerprint(activity_identity(activity, "5d60abb1-950a-49bb-bf3c-5423102aa8db"))
    legacy_b = csv_row_fingerprint(activity_identity(activity, "e0e2fb30-c3d7-4083-8581-9910978be40b"))
    durable_a = csv_row_fingerprint(activity_identity(activity, DURABLE_KEY))
    durable_b = csv_row_fingerprint(activity_identity(activity, DURABLE_KEY))

    # DEFECT GUARD: a reconnect changes Account.id; keying on it re-imports all
    # history. Keying on the institution identity does not.
    assert legacy_a != legacy_b
    assert durable_a == durable_b


# ----------------------------------------------------------------- positions


def test_positions_split_into_holdings_and_explicit_skips():
    positions = load("INDIVIDUAL_positions_all.json")["results"]
    mapped = [map_position(position) for position in positions]

    holdings = {row.symbol: row for row in mapped if row.is_holding}
    skipped = {row.symbol: row for row in mapped if not row.is_holding}

    assert set(holdings) == {"AAPL", "MSFT", "TSLA", "SPY"}
    assert set(skipped) == {"BTC", "ETH", "SOL", "USDC"}
    assert {row.skip_reason for row in skipped.values()} == {
        "unsupported_instrument_kind:crypto"
    }

    aapl = holdings["AAPL"]
    assert (aapl.units, aapl.price, aapl.unit_cost, aapl.total_cost, aapl.currency) == (
        Decimal("5"),
        Decimal("180.5"),
        Decimal("175"),
        Decimal("875"),
        "USD",
    )


def test_cash_equivalent_position_is_reported_not_dropped():
    positions = load("IRA_positions_all.json")["results"]
    spaxx = next(row for row in positions if row["instrument"]["symbol"] == "SPAXX")

    mapped = map_position(spaxx)

    assert not mapped.is_holding
    assert mapped.skip_reason == "cash_equivalent_position"
    assert mapped.cash_equivalent_value == Decimal("3500")


def test_short_position_is_rejected_not_clamped():
    short = {
        "instrument": {"kind": "stock", "symbol": "AAPL", "currency": "USD"},
        "units": "-2",
        "price": "100",
        "cost_basis": "90",
        "currency": "USD",
    }

    assert map_position(short).skip_reason == "short_position"


def test_total_cost_shaped_basis_is_flagged():
    unit_cost, flag = resolve_unit_cost({"units": "10", "price": "1", "cost_basis": "500"})

    assert unit_cost == Decimal("500")
    assert flag == "cost_basis_looks_like_total_cost"


# ---------------------------------------------------------------------- cash


def test_balances_are_the_cash_authority():
    rows = build_cash_rows(load("IRA_balances.json"), [])

    assert rows == [
        {
            "currency": "USD",
            "cash": Decimal("12500.0"),
            "buying_power": Decimal("12500.0"),
            "source": "balances",
        }
    ]


def test_cash_equivalent_is_folded_only_when_balances_do_not_cover_it():
    positions = [map_position(row) for row in load("IRA_positions_all.json")["results"]]

    covered = build_cash_rows(load("IRA_balances.json"), positions)
    uncovered = build_cash_rows([], positions)

    assert [row["source"] for row in covered] == ["balances"]
    assert any(
        row["source"] == "cash_equivalent_position"
        and row["currency"] == "USD"
        and row["cash"] == Decimal("3500")
        for row in uncovered
    )


def test_cash_sum_converts_at_the_requested_date_and_never_drops_unconverted():
    class Fx:
        def __init__(self, rate):
            self.rate = rate
            self.calls = []

        def get_rate(self, source, target, on):
            self.calls.append((source, target, on))
            return self.rate

    rows = [{"cash": Decimal("10"), "currency": "CAD"}]
    converted = Fx(Decimal("1.25"))

    assert sum_cash_rows(rows, "USD", converted, "2026-12-07") == Decimal("12.50")
    assert converted.calls == [("CAD", "USD", "2026-12-07")]
    assert sum_cash_rows(rows, "USD", Fx(None), "2026-12-07") == Decimal("10")
