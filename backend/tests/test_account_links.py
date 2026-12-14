"""Behaviour tests for CSV <-> live logical-account linking.

The rules under test:
* type compatibility gates a candidate (RRSP never pairs with TFSA),
* overlap scores the candidate and the best one wins,
* an empty live account gets no suggestion,
* a rejected pair is never re-proposed,
* the performance merge uses the linked side only outside the presented side's
  own coverage, so no date is counted twice,
* the account read model presents exactly one side of a confirmed link.
"""

from __future__ import annotations

from types import SimpleNamespace

from application.services.portfolio_service import PortfolioService
from infrastructure.repositories import portfolio_repository as pr_module
from infrastructure.repositories.portfolio_repository import PortfolioRepository
from services.snaptrade import reconcile


def _live(account_type: str, currency: str = "CAD") -> dict:
    return {
        "account_id": 26,
        "user_id": 1,
        "account_name": "Wealthsimple Trade TFSA",
        "account_type": account_type,
        "currency": currency,
        "data_source": "snaptrade",
        "is_active": True,
    }


def _csv(account_id: int, account_type: str, currency: str = "CAD") -> dict:
    return {
        "account_id": account_id,
        "user_id": 1,
        "account_name": f"csv {account_id}",
        "account_type": account_type,
        "currency": currency,
        "account_external_id": f"H{account_id}",
        "data_source": "csv_import",
        "is_active": True,
    }


def _patch_world(monkeypatch, *, live_symbols, csv_rows, symbols, txns, decided=(set(), set())):
    monkeypatch.setattr(reconcile, "_live_account", lambda _aid: _live("TFSA"))
    monkeypatch.setattr(reconcile, "_latest_live_symbols", lambda _bid: set(live_symbols))
    monkeypatch.setattr(reconcile, "_csv_candidates", lambda _uid: csv_rows)
    monkeypatch.setattr(reconcile, "_csv_symbols", lambda aid: set(symbols.get(aid, set())))
    monkeypatch.setattr(reconcile, "_event_symbols", lambda aid: set(txns.get(aid, set())))
    monkeypatch.setattr(reconcile, "_broker_identity", lambda _bid: {})
    monkeypatch.setattr(reconcile, "_already_decided", lambda _uid, _lid: decided)


# --------------------------------------------------------------------- matcher


def test_canonical_types_join_both_vocabularies():
    assert reconcile.canonical_account_type("TFSA") == "tfsa"
    assert reconcile.canonical_account_type("Wealthsimple Trade TFSA") == "tfsa"
    assert reconcile.canonical_account_type("Non-registered") == "non_registered"
    assert reconcile.canonical_account_type("PERSONAL") == "non_registered"
    assert reconcile.canonical_account_type("Crypto") == "crypto"
    assert reconcile.canonical_account_type("AP.UN") == "other"


def test_jaccard_is_zero_for_empty_sets():
    assert reconcile.jaccard(set(), {"A"}) == 0.0
    assert reconcile.jaccard({"a", "b"}, {"B", "C"}) == 1 / 3


def test_type_compatible_overlap_wins_and_cross_type_is_excluded(monkeypatch):
    _patch_world(
        monkeypatch,
        live_symbols={"AAA", "BBB", "CCC"},
        csv_rows=[
            _csv(9, "TFSA"),
            _csv(8, "RRSP"),
            _csv(7, "Non-registered"),
        ],
        symbols={
            9: {"AAA", "BBB", "CCC"},
            8: {"AAA", "BBB", "CCC"},  # perfect overlap, wrong account type
            7: {"AAA", "BBB", "CCC"},
        },
        txns={9: {"AAA"}, 8: {"AAA"}, 7: {"AAA"}, 26: {"AAA"}},
    )

    out = reconcile.find_candidates(user_id=1, live_account_id=26, broker_account_id=10)

    assert [c["csv_account_id"] for c in out] == [9]
    assert out[0]["match_score"] == 1.0
    assert out[0]["evidence"]["holdings_overlap"] == 1.0


def test_empty_live_account_is_never_matched_on_type_alone(monkeypatch):
    _patch_world(
        monkeypatch,
        live_symbols=set(),
        csv_rows=[_csv(9, "TFSA")],
        symbols={9: {"AAA"}},
        txns={9: {"AAA"}},
    )

    assert reconcile.find_candidates(user_id=1, live_account_id=26, broker_account_id=10) == []


def test_rejected_pair_is_not_re_proposed(monkeypatch):
    _patch_world(
        monkeypatch,
        live_symbols={"AAA", "BBB"},
        csv_rows=[_csv(9, "TFSA")],
        symbols={9: {"AAA", "BBB"}},
        txns={9: {"AAA"}},
        decided=(set(), {9}),
    )

    assert reconcile.find_candidates(user_id=1, live_account_id=26, broker_account_id=10) == []


def test_best_overlap_ranks_first(monkeypatch):
    _patch_world(
        monkeypatch,
        live_symbols={"AAA", "BBB", "CCC", "DDD"},
        csv_rows=[_csv(9, "TFSA"), _csv(12, "TFSA")],
        symbols={9: {"AAA", "BBB", "CCC", "DDD"}, 12: {"AAA"}},
        txns={9: {"AAA"}, 12: {"AAA"}},
    )

    out = reconcile.find_candidates(user_id=1, live_account_id=26, broker_account_id=10)

    assert [c["csv_account_id"] for c in out] == [9, 12]
    assert out[0]["match_score"] > out[1]["match_score"]
    assert out[0]["evidence"]["runner_up_score"] == out[1]["match_score"]


# ------------------------------------------------------------ history stitching


def _snap(account_id: int, day: str, value: float, net_deposits: float = 0.0) -> dict:
    return {
        "account_id": account_id,
        "snapshot_date": day,
        "total_value": value,
        "cost_basis": value,
        "cash_balance": 0.0,
        "net_deposits": net_deposits,
    }


def test_merge_uses_partner_only_outside_presented_coverage():
    rows = [
        _snap(9, "2021-01-01", 100.0),
        _snap(9, "2026-12-10", 200.0),
        _snap(26, "2026-12-10", 300.0),
        _snap(26, "2026-12-11", 310.0),
    ]

    merged = PortfolioService._merge_linked_history(rows, [26], {26: 9})

    dates = [(r["account_id"], r["snapshot_date"]) for r in merged]
    assert dates == [(26, "2021-01-01"), (26, "2026-12-10"), (26, "2026-12-11")]
    # The CSV row on the boundary date is dropped, not added to the live row.
    values = {r["snapshot_date"]: r["total_value"] for r in merged}
    assert values["2026-12-10"] == 300.0


def test_merge_uses_all_partner_rows_when_presented_has_none():
    rows = [_snap(9, "2021-01-01", 100.0), _snap(9, "2022-01-01", 110.0)]

    merged = PortfolioService._merge_linked_history(rows, [26], {26: 9})

    assert [(r["account_id"], r["snapshot_date"]) for r in merged] == [
        (26, "2021-01-01"),
        (26, "2022-01-01"),
    ]


def test_merge_keeps_partner_after_presented_coverage_when_csv_is_primary():
    rows = [
        _snap(9, "2021-01-01", 100.0),
        _snap(9, "2026-11-01", 150.0),
        _snap(26, "2026-12-12", 400.0),
    ]

    merged = PortfolioService._merge_linked_history(rows, [9], {9: 26})

    assert [(r["account_id"], r["snapshot_date"]) for r in merged] == [
        (9, "2021-01-01"),
        (9, "2026-11-01"),
        (9, "2026-12-12"),
    ]


def test_merge_offsets_live_net_deposits_to_partner_close():
    """The stitch must not invent a withdrawal at the CSV/live seam.

    Measured on the live account set: the CSV TFSA ledger closed at 34,982.02
    while the live TFSA ledger's first snapshot started at 17,902.92, so the
    served cumulative line dropped 17,079.10 on 2026-04-30. A deposit ledger
    can only be continuous across the seam.
    """
    rows = [
        _snap(9, "2026-04-29", 50000.0, net_deposits=34982.02),
        _snap(26, "2026-04-30", 51000.0, net_deposits=17902.92),
        _snap(26, "2026-05-01", 51000.0, net_deposits=20902.92),
    ]

    merged = PortfolioService._merge_linked_history(rows, [26], {26: 9})

    by_date = {r["snapshot_date"]: r for r in merged}
    assert by_date["2026-04-29"]["net_deposits"] == 34982.02
    assert by_date["2026-04-30"]["net_deposits"] == 34982.02, "no seam step"
    assert by_date["2026-05-01"]["net_deposits"] == 37982.02, "real +3,000 kept"
    # Inputs are not mutated: the live snapshot row is still the ledger total.
    assert rows[1]["net_deposits"] == 17902.92


def test_merge_offsets_partner_tail_to_live_close():
    """A partner row after live coverage continues the live level too."""
    rows = [
        _snap(9, "2021-01-01", 100.0, net_deposits=100.0),
        _snap(26, "2026-12-10", 300.0, net_deposits=150.0),
        _snap(9, "2026-12-20", 320.0, net_deposits=400.0),
        _snap(9, "2026-12-21", 320.0, net_deposits=450.0),
    ]

    merged = PortfolioService._merge_linked_history(rows, [26], {26: 9})

    by_date = {r["snapshot_date"]: r for r in merged}
    assert by_date["2026-12-10"]["net_deposits"] == 100.0
    assert by_date["2026-12-20"]["net_deposits"] == 100.0, "tail starts at live close"
    assert by_date["2026-12-21"]["net_deposits"] == 150.0, "later +50 delta kept"


# ---------------------------------------------------------------- read model


class _Query:
    def __init__(self, rows):
        self._rows = rows

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, *_args, **_kwargs):
        return self

    def order(self, *_args, **_kwargs):
        return self

    def execute(self):
        return SimpleNamespace(data=self._rows)


class _Client:
    def __init__(self, accounts):
        self._accounts = accounts

    def table(self, name):
        assert name == "portfolio_accounts"
        return _Query(self._accounts)


class _LinkClient:
    def __init__(self, rows):
        self._rows = rows

    def table(self, name):
        assert name == "portfolio_account_links"
        return _Query(self._rows)


def test_primary_for_account_maps_a_hidden_side_to_the_presented_one():
    from infrastructure.repositories.account_link_repository import (
        AccountLinkRepository,
    )

    repo = AccountLinkRepository(
        client=_LinkClient(
            [
                {
                    "csv_account_id": 9,
                    "live_account_id": 26,
                    "primary_side": "live",
                }
            ]
        )
    )

    assert repo.primary_for_account(1, 9) == 26
    assert repo.primary_for_account(1, 26) == 26
    assert repo.primary_for_account(1, 99) == 99


def test_read_model_hides_the_non_primary_side_of_a_confirmed_link(monkeypatch):
    accounts = [
        {"account_id": 9, "account_name": "CSV TFSA"},
        {"account_id": 26, "account_name": "Live TFSA"},
    ]
    repo = PortfolioRepository(client=_Client(accounts))

    class _Links:
        def __init__(self, _client):
            pass

        def hidden_account_ids(self, _user_id):
            return {9}

    monkeypatch.setattr(pr_module, "AccountLinkRepository", _Links, raising=False)

    # The lazy import inside get_user_accounts resolves the patched module
    # attribute, so patch the class where it lives.
    import infrastructure.repositories.account_link_repository as alr_module

    monkeypatch.setattr(alr_module, "AccountLinkRepository", _Links)

    visible = repo.get_user_accounts(1)
    both = repo.get_user_accounts(1, include_linked=True)

    assert [a["account_id"] for a in visible] == [26]
    assert [a["account_id"] for a in both] == [9, 26]
