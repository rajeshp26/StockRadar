"""Map SnapTrade payloads onto the canonical portfolio model.

This is the production port of the verified reference implementation in
``backend/scripts/poc/snaptrade_mapping_poc.py`` (142/142 checks green). The
algorithm is deliberately identical; the differences are only the container
types (``MappedActivity`` instead of the POC's ``ParsedTransaction``) and the
addition of vendor activity types that were not present when the design was
written but which the live sandbox returns (see ``ACTIVITY_MAP`` comments).

The canonical vocabulary is not invented here: it is the set
``ReplayEngine.CASH_ACTIVITY_TYPES`` / ``HOLDING_ACTIVITY_TYPES`` actually
handles (``shared/replay_engine.py``). A row mapped to any other string is
silently ignored by replay, which is exactly the failure this module prevents.

Every unmapped upstream type is reported with a reason; nothing is dropped
quietly.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from shared.portfolio_event_payload import csv_row_fingerprint
from shared.replay_engine import ReplayEngine

#: Suffixes ``_provider_lookup_symbol`` can restore. Only these are hyphenated;
#: hyphenating any other suffix produces a ticker the provider boundary cannot
#: turn back into the vendor symbol.
HYPHENATED_SUFFIXES = (".TO", ".V", ".NE")

#: ``Instrument.kind`` values ``portfolio_holdings`` can represent (a real
#: security resolvable to a ``companies`` row).
SUPPORTED_INSTRUMENT_KINDS = frozenset(
    {"stock", "etf", "mutualfund", "cef", "adr", "preferred_stock"}
)

#: ``SecurityType.code`` (legacy ``Position`` payload) -> normalised kind.
UNIVERSAL_TYPE_CODE_TO_KIND = {
    "cs": "stock",
    "et": "etf",
    "oef": "mutualfund",
    "cef": "cef",
    "ad": "adr",
    "ps": "preferred_stock",
    "bnd": "bond",
    "crypto": "crypto",
    "pm": "other",
    "rt": "other",
    "struct": "other",
    "ut": "other",
    "wi": "other",
    "wt": "other",
}

#: SnapTrade ``type`` -> (internal activity_type, sub_type, direction,
#: cash sign, quantity sign). Cash sign applies to ``abs(amount)`` so the mapping
#: is stable whichever convention a brokerage uses. Quantity sign is what replay
#: uses to decide buy vs sell; ``0`` keeps the delivered sign (direction-less
#: security transfer).
#:
#: Types marked "live" were absent from the design pass and were observed in the
#: real sandbox payloads. They are mapped conservatively onto vocabulary the
#: replay engine already handles:
#:   * DISTRIBUTION / REBATE / RETURN_OF_CAPITAL are cash activities;
#:   * INTERNAL_ASSET_TRANSFER_IN/OUT move securities;
#:   * INTERNAL_CASH_TRANSFER_IN/OUT move cash.
ACTIVITY_MAP: dict[str, tuple[str, str, str | None, int, int]] = {
    "BUY": ("Trade", "BUY", "LONG", -1, +1),
    "SELL": ("Trade", "SELL", "LONG", +1, -1),
    "DIVIDEND": ("Dividend", "DIV", None, +1, 0),
    "SUBSTITUTE_DIVIDEND": ("Dividend", "DIST", None, +1, 0),
    "CAPITAL_GAINS_LONG": ("Dividend", "DIST", None, +1, 0),
    "CAPITAL_GAINS_SHORT": ("Dividend", "DIST", None, +1, 0),
    "DISTRIBUTION": ("Dividend", "DIST", None, +1, 0),  # live
    "INTEREST": ("Interest", "INTEREST", None, +1, 0),
    "FEE": ("Fee", "FEE", None, -1, 0),
    "REBATE": ("Fee", "REBATE", None, +1, 0),  # live: a rebate is a negative fee
    "TAX": ("WithholdingTax", "TAX", None, -1, 0),
    "RETURN_OF_CAPITAL": ("ReturnOfCapital", "ROC", None, +1, 0),  # live
    "CONTRIBUTION": ("MoneyMovement", "CONTRIBUTION", None, +1, 0),
    "WITHDRAWAL": ("MoneyMovement", "WITHDRAWAL", None, -1, 0),
    "TRANSFER": ("InternalSecurityTransfer", "TRANSFER", None, 0, 0),
    "EXTERNAL_ASSET_TRANSFER_IN": ("InternalSecurityTransfer", "TRANSFER_IN", None, 0, +1),
    "EXTERNAL_ASSET_TRANSFER_OUT": ("InternalSecurityTransfer", "TRANSFER_OUT", None, 0, -1),
    "INTERNAL_ASSET_TRANSFER_IN": ("InternalSecurityTransfer", "TRANSFER_IN", None, 0, +1),  # live
    "INTERNAL_ASSET_TRANSFER_OUT": ("InternalSecurityTransfer", "TRANSFER_OUT", None, 0, -1),  # live
    "INTERNAL_CASH_TRANSFER_IN": ("MoneyMovement", "TRANSFER_IN", None, +1, 0),  # live
    "INTERNAL_CASH_TRANSFER_OUT": ("MoneyMovement", "TRANSFER_OUT", None, -1, 0),  # live
}

#: Types with a documented reason instead of a mapping.
UNSUPPORTED: dict[str, str] = {
    "SPLIT": "handled by the market-data splits reconciler, not by transactions",
    "REVERSE_SPLIT": "handled by the market-data splits reconciler, not by transactions",
    "SPINOFF": "no replay semantics for a spinoff distribution share movement",
    "STOCK_MERGER": "no replay semantics for a merger share exchange",
    "MERGER": "no replay semantics for a merger share exchange",
    "ADJUSTMENT": "no replay semantics; surfaced as a sync warning",
    "OPTIONEXPIRATION": "options are out of v1 scope (companies cannot key a contract)",
    "OPTIONASSIGNMENT": "options are out of v1 scope (companies cannot key a contract)",
    "OPTIONEXERCISE": "options are out of v1 scope (companies cannot key a contract)",
    "BUY_TO_OPEN": "options are out of v1 scope (companies cannot key a contract)",
    "BUY_TO_CLOSE": "options are out of v1 scope (companies cannot key a contract)",
    "SELL_TO_OPEN": "options are out of v1 scope (companies cannot key a contract)",
    "SELL_TO_CLOSE": "options are out of v1 scope (companies cannot key a contract)",
}

#: Activity types that imply a security. If such a row has no instrument the
#: mapping is ``missing_symbol`` rather than a cash row (§10.3).
_SECURITY_ACTIVITY_TYPES = frozenset({"BUY", "SELL", "REI", "STOCK_DIVIDEND"})


def dec(value: Any) -> Decimal:
    return Decimal(str(value)) if value not in (None, "") else Decimal("0")


def stored_symbol(symbol: str) -> str:
    """``HBND.U.TO`` -> ``HBND.U-TO`` (see design §10.2)."""
    value = symbol.strip().upper()
    for suffix in HYPHENATED_SUFFIXES:
        if value.endswith(suffix):
            return value[: -len(suffix)] + "-" + suffix[1:]
    return value


def parse_ts(raw: Any) -> datetime:
    parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def normalise_instrument(raw: Any) -> dict[str, Any]:
    """Normalise both position payload shapes to one descriptor."""
    if not isinstance(raw, dict):
        return {}
    if "kind" in raw:
        return {
            "kind": str(raw.get("kind") or "").lower(),
            "symbol": raw.get("symbol"),
            "exchange": raw.get("exchange"),
            "description": raw.get("description"),
            "currency": raw.get("currency"),
        }
    universal = raw.get("symbol") or {}
    if not isinstance(universal, dict):
        return {}
    code = str((universal.get("type") or {}).get("code") or "").lower()
    exchange = universal.get("exchange")
    return {
        "kind": UNIVERSAL_TYPE_CODE_TO_KIND.get(code, "other"),
        "symbol": universal.get("symbol"),
        "exchange": exchange.get("code") if isinstance(exchange, dict) else exchange,
        "description": universal.get("description") or raw.get("description"),
        "currency": (universal.get("currency") or {}).get("code")
        if isinstance(universal.get("currency"), dict)
        else universal.get("currency"),
        "type_code": code,
    }


def activity_currency(activity: dict[str, Any]) -> str | None:
    """Currency ``amount`` is denominated in (``priced_in.code``).

    A missing ``priced_in`` is never defaulted to CAD: guessing a currency
    silently mis-states every cash total, so the caller reports
    ``missing_currency`` instead.
    """
    priced_in = activity.get("priced_in") or {}
    if isinstance(priced_in, dict) and priced_in.get("code"):
        return str(priced_in["code"]).upper()
    return None


def activity_identity(activity: dict[str, Any], account_external_id: str) -> dict[str, Any]:
    """Identity of one activity, built from upstream content only (design §11.2).

    Keyed by ``CSV_ROW_IDENTITY_FIELDS`` names so ``csv_row_fingerprint`` is
    reused unchanged. ``activity_type`` holds the raw upstream ``type`` and
    ``net_cash_amount`` the raw ``amount``; ``description`` and
    ``transaction_id`` are excluded (see the POC docstring).
    """
    instrument = normalise_instrument(activity.get("instrument"))
    when = parse_ts(activity["date"])
    return {
        "account_external_id": account_external_id,
        "transaction_date": when.date().isoformat(),
        "effective_time": when.strftime("%H:%M:%S") if when.time() != datetime.min.time() else None,
        "activity_type": str(activity.get("type") or "").upper(),
        "activity_sub_type": None,
        "direction": None,
        "symbol": instrument.get("symbol"),
        "security_name": instrument.get("description"),
        "currency": activity_currency(activity),
        "quantity": activity.get("units"),
        "unit_price": activity.get("price"),
        "commission": activity.get("fee"),
        "net_cash_amount": activity.get("amount"),
        "description": None,
    }


@dataclass(frozen=True)
class MappedActivity:
    """One canonical ``transaction_imported`` row, before keying/company ids."""

    account_external_id: str
    transaction_date: str
    settlement_date: str | None
    activity_type: str
    activity_sub_type: str | None
    direction: str | None
    symbol: str | None
    raw_symbol: str | None
    security_name: str | None
    currency: str
    quantity: Decimal | None
    unit_price: Decimal | None
    net_cash_amount: Decimal
    commission: Decimal
    description: str | None
    exchange_override: str | None
    row_fingerprint: str
    company_id: int | None = field(default=None, compare=False)
    #: Vendor listing venue (MIC, e.g. ``XTSE``). Kept so a created company row
    #: can carry the real exchange instead of ``UNKNOWN``.
    exchange: str | None = None


def _base_activity(
    *,
    activity: dict[str, Any],
    account_external_id: str,
    activity_type: str,
    activity_sub_type: str,
    direction: str | None,
    net_cash: Decimal,
    quantity: Decimal | None,
    unit_price: Decimal | None,
) -> MappedActivity:
    instrument = normalise_instrument(activity.get("instrument"))
    raw_symbol = instrument.get("symbol")
    return MappedActivity(
        account_external_id=account_external_id,
        transaction_date=parse_ts(activity["date"]).date().isoformat(),
        # The Activity shape carries no settlement date; inventing one would be
        # a fabrication, and replay tolerates None (as it does a blank CSV).
        settlement_date=None,
        activity_type=activity_type,
        activity_sub_type=activity_sub_type,
        direction=direction,
        symbol=stored_symbol(raw_symbol) if raw_symbol else None,
        raw_symbol=raw_symbol,
        security_name=instrument.get("description"),
        currency=activity_currency(activity) or "",
        quantity=quantity,
        unit_price=unit_price,
        net_cash_amount=net_cash,
        commission=dec(activity.get("fee")),
        description=activity.get("description"),
        # No CDR inference from provider data (design R-4).
        exchange_override=None,
        row_fingerprint=csv_row_fingerprint(
            activity_identity(activity, account_external_id)
        ),
        exchange=instrument.get("exchange"),
    )


def map_activity(
    activity: dict[str, Any], account_external_id: str
) -> tuple[list[MappedActivity], str | None]:
    """Return ``(mapped_rows, unsupported_reason)``.

    ``REI`` intentionally becomes two rows (dividend + reinvested buy), matching
    how the CSV path models a reinvestment; one event cannot both add cash and
    add shares.
    """
    kind = str(activity.get("type") or "").upper()
    if kind in UNSUPPORTED:
        return [], UNSUPPORTED[kind]
    if activity_currency(activity) is None:
        return [], "missing_currency"

    instrument = normalise_instrument(activity.get("instrument"))
    has_security = bool(instrument.get("symbol"))
    if kind in _SECURITY_ACTIVITY_TYPES and not has_security:
        return [], "missing_symbol"

    # §8.5: ``portfolio_holdings`` keys on ``company_id``; crypto, options and
    # other non-equity kinds have no representation. An activity that carries
    # such an instrument is rejected loudly (recorded in ``unsupported_types``)
    # instead of being appended as a ``Trade`` that replay would turn into a
    # holding the read model cannot represent.
    if has_security and instrument.get("kind") not in SUPPORTED_INSTRUMENT_KINDS:
        return [], f"unsupported_instrument_kind:{instrument.get('kind') or 'unknown'}"

    amount = abs(dec(activity.get("amount")))
    units = abs(dec(activity.get("units"))) if activity.get("units") not in (None, "") else None
    price = dec(activity.get("price")) if activity.get("price") not in (None, "") else None

    if kind == "REI":
        dividend = _base_activity(
            activity=activity,
            account_external_id=account_external_id,
            activity_type="Dividend",
            activity_sub_type="REI",
            direction=None,
            net_cash=amount,
            quantity=None,
            unit_price=None,
        )
        purchase = _base_activity(
            activity=activity,
            account_external_id=account_external_id,
            activity_type="Trade",
            activity_sub_type="BUY",
            direction="LONG",
            net_cash=-amount,
            quantity=units,
            unit_price=price if price is not None else (amount / units if units else None),
        )
        return [dividend, purchase], None

    if kind == "STOCK_DIVIDEND":
        return [
            _base_activity(
                activity=activity,
                account_external_id=account_external_id,
                activity_type="Trade",
                activity_sub_type="STOCK_DIVIDEND",
                direction="LONG",
                net_cash=Decimal("0"),
                quantity=units,
                unit_price=Decimal("0"),
            )
        ], None

    mapped = ACTIVITY_MAP.get(kind)
    if not mapped:
        return [], f"unmapped activity type {kind!r}"

    activity_type, sub_type, direction, sign, qty_sign = mapped

    # A `TRANSFER` with no instrument is a cash transfer, not a security
    # transfer. The live payload sends `instrument: null` for "Cash transfer";
    # treating it as an IST would create a holding-less share movement.
    if kind == "TRANSFER" and not has_security:
        return [
            _base_activity(
                activity=activity,
                account_external_id=account_external_id,
                activity_type="MoneyMovement",
                activity_sub_type="TRANSFER",
                direction=None,
                # Direction is not stated by the payload; keep the delivered sign.
                net_cash=dec(activity.get("amount")),
                quantity=None,
                unit_price=None,
            )
        ], None

    # Quantity sign is set from the type, never inherited: replay branches on
    # quantity > 0 vs < 0, so a SELL delivered with positive units would be
    # replayed as a buy.
    quantity: Decimal | None = None
    if activity_type in ReplayEngine.HOLDING_ACTIVITY_TYPES and units is not None:
        quantity = -units if qty_sign < 0 else units if qty_sign > 0 else dec(activity.get("units"))

    # An IST is not a cash activity, but replay derives its cost per share from
    # abs(net_cash_amount) / quantity. Zeroing it would zero the transferred
    # position's cost basis, so the transfer value is carried instead.
    if activity_type == "InternalSecurityTransfer":
        net_cash = amount
        if net_cash == 0 and units and price is not None:
            net_cash = abs(units) * price
    else:
        net_cash = amount * sign

    return [
        _base_activity(
            activity=activity,
            account_external_id=account_external_id,
            activity_type=activity_type,
            activity_sub_type=sub_type,
            direction=direction,
            net_cash=net_cash,
            quantity=quantity,
            unit_price=price,
        )
    ], None


@dataclass(frozen=True)
class MappedPosition:
    """One ``/positions/all`` row, including rows that must not become holdings."""

    symbol: str | None
    instrument_kind: str
    security_name: str | None
    currency: str | None
    units: Decimal
    price: Decimal
    unit_cost: Decimal
    total_cost: Decimal
    cash_equivalent: bool
    cash_equivalent_value: Decimal
    skip_reason: str | None
    cost_flag: str | None
    raw: dict[str, Any]
    #: Vendor listing venue (MIC, e.g. ``XTSE``).
    exchange: str | None = None

    @property
    def is_holding(self) -> bool:
        return self.skip_reason is None


def resolve_unit_cost(position: dict[str, Any]) -> tuple[Decimal, str | None]:
    """Per-unit cost for either position payload, with a total-cost guard."""
    for field_name in ("average_purchase_price", "cost_basis"):
        if position.get(field_name) is not None:
            unit_cost = dec(position[field_name])
            units = abs(dec(position.get("units")))
            price = dec(position.get("price"))
            market = units * price
            total = units * unit_cost
            if units > 1 and market > 0 and total > market * 5:
                return unit_cost, "cost_basis_looks_like_total_cost"
            return unit_cost, None
    return Decimal("0"), "missing_cost_basis"


def map_position(position: dict[str, Any]) -> MappedPosition:
    """Map one position to a holding-or-skip descriptor.

    Rejects rather than repairs: a short position is not clamped to a long one,
    and a cash-equivalent fund is not double-counted as a holding.
    """
    instrument = normalise_instrument(position.get("instrument") or position.get("symbol"))
    kind = instrument.get("kind") or ""
    symbol = instrument.get("symbol")
    units = dec(position.get("units"))
    price = dec(position.get("price"))
    market = abs(units) * price
    currency = str(position.get("currency") or instrument.get("currency") or "").upper() or None
    unit_cost, cost_flag = resolve_unit_cost(position)

    skip_reason: str | None = None
    cash_equivalent = bool(position.get("cash_equivalent"))
    if cash_equivalent:
        skip_reason = "cash_equivalent_position"
    elif kind not in SUPPORTED_INSTRUMENT_KINDS:
        skip_reason = f"unsupported_instrument_kind:{kind or 'unknown'}"
    elif units < 0:
        skip_reason = "short_position"
    elif units == 0:
        skip_reason = "zero_units"
    elif not symbol:
        skip_reason = "missing_symbol"

    return MappedPosition(
        symbol=stored_symbol(symbol) if symbol else None,
        instrument_kind=kind,
        security_name=instrument.get("description") or symbol,
        currency=currency,
        units=units,
        price=price,
        unit_cost=unit_cost,
        total_cost=abs(units) * unit_cost,
        cash_equivalent=cash_equivalent,
        cash_equivalent_value=market if cash_equivalent else Decimal("0"),
        skip_reason=skip_reason,
        cost_flag=cost_flag,
        raw=position,
        exchange=instrument.get("exchange"),
    )


def event_key(row: MappedActivity, occurrence: int) -> str:
    """``snaptrade_<sha256(upstream identity)[:32]>_<occurrence>``."""
    if not row.row_fingerprint:
        raise ValueError("row fingerprint is required")
    if occurrence < 0:
        raise ValueError("occurrence must be non-negative")
    return f"snaptrade_{row.row_fingerprint}_{occurrence}"
