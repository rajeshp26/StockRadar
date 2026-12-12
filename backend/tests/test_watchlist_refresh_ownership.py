"""BE-04 regression: financial refresh must require watchlist ownership."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from dependencies import (
    get_current_user_dep,
    get_watchlist_repository,
    get_watchlist_service,
    limiter,
)

PATH = "/stocks/AAPL/refresh-financials"


class _Repo:
    def __init__(self, owns_symbol: bool):
        self.owns_symbol = owns_symbol
        self.user_has_symbol_calls: list[tuple[int, str]] = []

    def find_user_by_auth_id(self, auth_id: str):
        return {"user_id": 42}

    def find_company_by_symbol(self, symbol: str):
        return {"company_id": 7} if symbol == "AAPL" else None

    def user_has_symbol(self, user_id: int, symbol: str) -> bool:
        self.user_has_symbol_calls.append((user_id, symbol))
        return self.owns_symbol


class _Service:
    def __init__(self):
        self.calls: list[dict] = []

    async def refresh_company_financials(self, **kwargs):
        self.calls.append(kwargs)
        return {"total_rows": 3}


@pytest.fixture
def client_factory(monkeypatch):
    from api.watchlist_items import router

    monkeypatch.setattr(limiter, "enabled", False)
    app = FastAPI()
    app.include_router(router)

    def build(repo: _Repo, service: _Service) -> TestClient:
        app.dependency_overrides[get_current_user_dep] = lambda: {"sub": "auth-user"}
        app.dependency_overrides[get_watchlist_repository] = lambda: repo
        app.dependency_overrides[get_watchlist_service] = lambda: service
        return TestClient(app)

    yield build
    app.dependency_overrides.clear()


def test_refresh_allowed_for_owned_symbol(client_factory):
    repo, service = _Repo(owns_symbol=True), _Service()
    client = client_factory(repo, service)

    response = client.post(PATH)

    assert response.status_code == 200, response.text
    assert repo.user_has_symbol_calls == [(42, "AAPL")]
    assert service.calls == [{"symbol": "AAPL", "company_id": 7}]


def test_refresh_denied_for_unowned_symbol(client_factory):
    repo, service = _Repo(owns_symbol=False), _Service()
    client = client_factory(repo, service)

    response = client.post(PATH)

    assert response.status_code == 404, response.text
    assert "not found in your watchlists" in response.json()["detail"]
    assert service.calls == []


def test_refresh_denied_for_unknown_symbol(client_factory):
    repo, service = _Repo(owns_symbol=True), _Service()
    unknown_path = "/stocks/ZZZZ/refresh-financials"

    response = client_factory(repo, service).post(unknown_path)

    assert response.status_code == 404, response.text
    assert service.calls == []
