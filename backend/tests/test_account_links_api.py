"""API contract for the CSV <-> live logical-account link actions."""

from __future__ import annotations

from fastapi import FastAPI
from starlette.testclient import TestClient

import api.portfolio as portfolio_api
from dependencies import get_current_user_dep


def _account(account_id: int, name: str, source: str) -> dict:
    return {
        "account_id": account_id,
        "account_name": name,
        "account_type": "TFSA",
        "currency": "CAD",
        "data_source": source,
        "is_active": True,
    }


class _FakeRepo:
    def __init__(self):
        self.calls: list[tuple] = []
        self.link = {
            "link_id": 2,
            "user_id": 1,
            "status": "suggested",
            "primary_side": "live",
            "match_method": "content",
            "match_score": 0.5,
            "evidence": {"holdings_overlap": 0.5},
            "created_at": "2026-12-12T00:00:00+00:00",
            "csv_account": _account(9, "TFSA (CSV)", "csv_import"),
            "live_account": _account(26, "TFSA (Live)", "snaptrade"),
        }

    def get(self, link_id):
        return self.link if link_id == 2 else None

    def list_for_user(self, user_id, status=None):
        if user_id != 1:
            return []
        if status is not None and status != self.link["status"]:
            return []
        return [self.link]

    def confirm(self, link_id, primary_side):
        self.calls.append(("confirm", link_id, primary_side))
        self.link["status"] = "confirmed"
        self.link["primary_side"] = primary_side
        return self.link

    def reject(self, link_id):
        self.calls.append(("reject", link_id))
        self.link["status"] = "rejected"
        return self.link

    def set_primary(self, link_id, primary_side):
        self.calls.append(("primary", link_id, primary_side))
        self.link["primary_side"] = primary_side
        return self.link


def _client(repo: _FakeRepo, user_id: int = 1) -> TestClient:
    app = FastAPI()
    app.include_router(portfolio_api.router)
    app.dependency_overrides[get_current_user_dep] = lambda: {"sub": "auth"}
    portfolio_api._resolve_db_user_id = lambda _sub: user_id  # type: ignore[assignment]
    portfolio_api.AccountLinkRepository = lambda: repo  # type: ignore[assignment]
    return TestClient(app, raise_server_exceptions=False)


def test_list_returns_both_sides_and_evidence():
    repo = _FakeRepo()
    with _client(repo) as client:
        resp = client.get("/portfolio/account-links")
    assert resp.status_code == 200
    body = resp.json()
    assert body["links"][0]["link_id"] == 2
    assert body["links"][0]["csv_account"]["account_id"] == 9
    assert body["links"][0]["live_account"]["data_source"] == "snaptrade"


def test_confirm_persists_the_chosen_primary_side():
    repo = _FakeRepo()
    with _client(repo) as client:
        resp = client.post(
            "/portfolio/account-links/2/confirm", json={"primary_side": "live"}
        )
    assert resp.status_code == 200
    assert repo.calls == [("confirm", 2, "live")]


def test_reject_persists_the_decision():
    repo = _FakeRepo()
    with _client(repo) as client:
        resp = client.post("/portfolio/account-links/2/reject")
    assert resp.status_code == 200
    assert repo.calls == [("reject", 2)]


def test_switch_primary_side():
    repo = _FakeRepo()
    repo.link["status"] = "confirmed"
    with _client(repo) as client:
        resp = client.post(
            "/portfolio/account-links/2/primary", json={"primary_side": "csv"}
        )
    assert resp.status_code == 200
    assert repo.calls == [("primary", 2, "csv")]


def test_foreign_link_is_forbidden():
    repo = _FakeRepo()
    with _client(repo, user_id=99) as client:
        resp = client.post("/portfolio/account-links/2/reject")
    assert resp.status_code == 403
    assert repo.calls == []


def test_unknown_status_is_rejected_before_the_query():
    repo = _FakeRepo()
    with _client(repo) as client:
        resp = client.get("/portfolio/account-links", params={"status": "bogus"})
    assert resp.status_code == 400
