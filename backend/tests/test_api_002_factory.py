"""API-002 factory tests: contract-shaped HTTP responses and safe fixture lifecycle."""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api import test_fixtures  # noqa: E402
from application.services.e2e_fixture_service import (  # noqa: E402
    E2EFixtureService,
    InvalidRunId,
)
from config import settings  # noqa: E402

TOKEN_HEADER = "X-E2E-Token"


def _manifest() -> dict:
    return {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "run_id": "ci-42",
        "watchlists": {
            "default": {"id": 11, "name": "My Watchlist", "item_count": 5},
            "dual_listing": {
                "id": 12,
                "name": "e2e:ci-42:dual",
                "item_count": 1,
                "nms_security_id": 2833,
                "neo_security_id": 3128,
            },
        },
    }


class TestFactoryRoute:
    @pytest.fixture
    def client(self, monkeypatch):
        monkeypatch.setenv("E2E_FACTORY_TOKEN", "unit-test-token")
        monkeypatch.setenv("E2E_TEST_EMAIL", "factory@example.test")
        monkeypatch.setattr(settings, "ENABLE_E2E_FIXTURE_FACTORY", True)
        monkeypatch.setattr(settings, "ENVIRONMENT", "development")
        service = SimpleNamespace(
            bootstrap=lambda run_id: _manifest(),
            delete_run=lambda run_id: True,
        )
        monkeypatch.setattr(test_fixtures, "_service", lambda: service)
        app = FastAPI()
        app.include_router(test_fixtures.router)
        with TestClient(app) as test_client:
            yield test_client

    def test_disabled_flag_returns_contract_404(self, client, monkeypatch):
        monkeypatch.setattr(settings, "ENABLE_E2E_FIXTURE_FACTORY", False)
        response = client.post(
            "/test-fixtures/bootstrap",
            json={"run_id": "ci-42"},
            headers={TOKEN_HEADER: "unit-test-token"},
        )
        assert response.status_code == 404
        assert response.json() == {"error": "fixture_factory_disabled"}

    def test_production_is_always_disabled(self, client, monkeypatch):
        monkeypatch.setattr(settings, "ENVIRONMENT", "production")
        response = client.post(
            "/test-fixtures/bootstrap",
            json={"run_id": "ci-42"},
            headers={TOKEN_HEADER: "unit-test-token"},
        )
        assert response.status_code == 404
        assert response.json() == {"error": "fixture_factory_disabled"}

    def test_missing_or_wrong_token_returns_401(self, client):
        for headers in ({}, {TOKEN_HEADER: "wrong"}):
            response = client.post(
                "/test-fixtures/bootstrap", json={"run_id": "ci-42"}, headers=headers
            )
            assert response.status_code == 401
            assert response.json() == {"error": "invalid_e2e_token"}

    def test_extra_field_and_unsafe_run_id_return_422(self, client):
        headers = {TOKEN_HEADER: "unit-test-token"}
        extra = client.post(
            "/test-fixtures/bootstrap",
            json={"run_id": "ci-42", "owner_email": "leak@example.test"},
            headers=headers,
        )
        assert extra.status_code == 422
        assert extra.json() == {"error": "invalid_bootstrap_request"}
        unsafe = client.post(
            "/test-fixtures/bootstrap", json={"run_id": "../etc"}, headers=headers
        )
        assert unsafe.status_code == 422
        assert unsafe.json() == {"error": "invalid_run_id"}

    def test_bootstrap_returns_id_only_manifest(self, client):
        response = client.post(
            "/test-fixtures/bootstrap",
            json={"run_id": "ci-42"},
            headers={TOKEN_HEADER: "unit-test-token"},
        )
        assert response.status_code == 201
        body = response.json()
        assert body == _manifest() | {"generated_at": body["generated_at"]}
        serialized = json.dumps(body).lower()
        for forbidden in ("email", "password", "token", "auth_id", "user_id"):
            assert forbidden not in serialized

    def test_delete_is_run_scoped_and_contract_shaped(self, client, monkeypatch):
        deleted: list[str] = []
        monkeypatch.setattr(
            test_fixtures, "_service",
            lambda: SimpleNamespace(delete_run=lambda run_id: deleted.append(run_id) or True),
        )
        ok = client.delete(
            "/test-fixtures/bootstrap/ci-42",
            headers={TOKEN_HEADER: "unit-test-token"},
        )
        assert ok.status_code == 204
        assert ok.content == b""
        assert deleted == ["ci-42"]

        monkeypatch.setattr(
            test_fixtures, "_service", lambda: SimpleNamespace(delete_run=lambda run_id: False)
        )
        missing = client.delete(
            "/test-fixtures/bootstrap/ci-42",
            headers={TOKEN_HEADER: "unit-test-token"},
        )
        assert missing.status_code == 404
        assert missing.json() == {"error": "run_not_found"}


class FakeQuery:
    def __init__(self, client: "FakeClient", table: str):
        self.client = client
        self.table = table
        self.filters: list[tuple[str, object]] = []
        self.operation = "select"
        self.payload: dict | None = None

    def select(self, *_columns: str) -> "FakeQuery":
        return self

    def eq(self, column: str, value: object) -> "FakeQuery":
        self.filters.append((column, value))
        return self

    def insert(self, payload: dict) -> "FakeQuery":
        self.operation = "insert"
        self.payload = dict(payload)
        return self

    def delete(self) -> "FakeQuery":
        self.operation = "delete"
        return self

    def execute(self) -> SimpleNamespace:
        rows = self.client.tables[self.table]
        if self.operation == "insert":
            row = dict(self.payload or {})
            id_field = {
                "watchlists": "id",
                "watchlist_items": "watchlist_item_id",
                "quotes": "quote_id",
            }.get(self.table, "id")
            if id_field not in row:
                row[id_field] = self.client.next_id(self.table)
            rows.append(row)
            return SimpleNamespace(data=[row])
        if self.operation == "delete":
            self.client.tables[self.table] = [
                row for row in rows if not self._matches(row)
            ]
            return SimpleNamespace(data=[])
        return SimpleNamespace(data=[row for row in rows if self._matches(row)])

    def _matches(self, row: dict) -> bool:
        return all(row.get(key) == value for key, value in self.filters)


class FakeClient:
    def __init__(self, email: str, auth_id: str):
        self.tables: dict[str, list[dict]] = defaultdict(list)
        self._ids: dict[str, int] = {}
        self.auth = SimpleNamespace(
            admin=SimpleNamespace(
                list_users=lambda: [SimpleNamespace(email=email, id=auth_id)]
            )
        )

    def table(self, name: str) -> FakeQuery:
        return FakeQuery(self, name)

    def next_id(self, table: str) -> int:
        value = self._ids.get(table, 100)
        self._ids[table] = value + 1
        return value


class TestFixtureService:
    @pytest.fixture
    def service(self, tmp_path: Path):
        email = "factory@example.test"
        client = FakeClient(email, "auth-1")
        client.tables["users"] = [{"user_id": 7, "auth_id": "auth-1"}]
        client.tables["securities"] = [
            {
                "security_id": sid,
                "company_id": 100 + index,
                "symbol": symbol,
                "exchange": exchange,
                "kind": kind,
            }
            for index, (sid, symbol, exchange, kind) in enumerate([
                (2833, "META", "NMS", "COMMON"),
                (3128, "META", "NEO", "CDR"),
                (4001, "AAPL", "NMS", "COMMON"),
                (4002, "MSFT", "NMS", "COMMON"),
                (4003, "GOOGL", "NMS", "COMMON"),
                (4004, "NVDA", "NMS", "COMMON"),
            ])
        ]
        profile = tmp_path / "profile.json"
        profile.write_text(json.dumps({
            "listings": [
                {
                    "security_id": sid,
                    "quote_current_price": 500.0 + index,
                    "quote_close_price": 499.0 + index,
                }
                for index, sid in enumerate((2833, 3128))
            ]
        }), encoding="utf-8")
        return E2EFixtureService(client, email=email, profile_path=profile)

    def test_bootstrap_is_id_only_and_idempotent(self, service: E2EFixtureService):
        first = service.bootstrap("ci-42")
        assert first["run_id"] == "ci-42"
        assert set(first) == {"version", "generated_at", "run_id", "watchlists"}
        assert first["watchlists"]["default"]["item_count"] == 5
        dual = first["watchlists"]["dual_listing"]
        assert dual["name"] == "e2e:ci-42:dual"
        assert dual["item_count"] == 1
        assert dual["nms_security_id"] == 2833
        assert dual["neo_security_id"] == 3128
        assert "email" not in json.dumps(first).lower()

        second = service.bootstrap("ci-42")
        assert second["watchlists"]["default"]["id"] == first["watchlists"]["default"]["id"]
        assert second["watchlists"]["dual_listing"]["id"] == dual["id"]
        assert second["watchlists"]["dual_listing"]["item_count"] == 1
        neo_rows = service._select(
            "watchlist_items", "watchlist_item_id", security_id=3128
        )
        assert neo_rows == []

    def test_delete_only_removes_run_scoped_fixture(self, service: E2EFixtureService):
        manifest = service.bootstrap("ci-42")
        default_id = manifest["watchlists"]["default"]["id"]
        service.client.tables["watchlists"].append(
            {"id": 999, "user_id": 7, "watchlist_name": "My Watchlist", "is_default": True}
        )
        service.client.tables["watchlist_items"].append(
            {"watchlist_item_id": 999, "watchlist_id": 999, "security_id": 4001}
        )

        assert service.delete_run("ci-42") is True
        names = [row["watchlist_name"] for row in service.client.tables["watchlists"]]
        assert "e2e:ci-42:dual" not in names
        assert "My Watchlist" in names
        assert default_id in [row["id"] for row in service.client.tables["watchlists"]]
        assert all(row["watchlist_id"] != manifest["watchlists"]["dual_listing"]["id"]
                   for row in service.client.tables["watchlist_items"])
        assert service.delete_run("ci-42") is False

    def test_unsafe_run_ids_are_rejected(self, service: E2EFixtureService):
        with pytest.raises(InvalidRunId):
            service.bootstrap("../etc")
        with pytest.raises(InvalidRunId):
            service.delete_run("bad id")
