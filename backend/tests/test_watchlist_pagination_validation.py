"""BE-07 regression: malformed pagination params must yield 422, not 500.

`page` and `page_size` are now typed, bounded FastAPI Query parameters. FastAPI
rejects invalid values before the handler runs, so the handler's broad
``except Exception -> 500`` can no longer mask client input errors.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

import api.watchlists as watchlists
from dependencies import get_current_user_dep


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(watchlists.router)
    app.dependency_overrides[get_current_user_dep] = lambda: {"sub": "auth-user"}
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize(
    "query",
    [
        "page=abc",
        "page=0",
        "page=-1",
        "page_size=",
        "page_size=abc",
        "page_size=0",
        "page_size=101",
    ],
)
def test_invalid_pagination_is_422(client, query):
    resp = client.get(f"/watchlists/1/prices?{query}")

    assert resp.status_code == 422


def test_formal_signature_declares_bounded_query_params():
    """Guard against reverting to raw ``int(query_params.get(...))`` parsing."""
    import inspect

    from fastapi.params import Query

    params = {
        name: p
        for name, p in inspect.signature(
            watchlists.get_watchlist_prices
        ).parameters.items()
    }

    assert "page" in params and "page_size" in params
    page_q, size_q = params["page"].default, params["page_size"].default
    assert isinstance(page_q, Query) and isinstance(size_q, Query)

    def bounds(q):
        return {
            type(m).__name__: (getattr(m, "ge", None), getattr(m, "le", None))
            for m in q.metadata
        }

    assert bounds(page_q)["Ge"] == (1, None)
    assert bounds(size_q)["Ge"] == (1, None)
    assert bounds(size_q)["Le"] == (None, 100)


def test_valid_pagination_reaches_handler(client):
    fake_supabase = MagicMock()
    fake_supabase.table.return_value.select.return_value.eq.return_value.execute.return_value = (
        MagicMock(data=[])
    )

    with (
        patch("api.watchlists.supabase", fake_supabase),
        patch("api.watchlists._resolve_db_user_id", return_value=1),
        patch("api.watchlists._assert_watchlist_ownership"),
        patch("shared.price_utils.build_price_snapshot", return_value={}),
    ):
        resp = client.get("/watchlists/1/prices?page=2&page_size=10")

    assert resp.status_code == 200
    assert resp.json()["pagination"]["page"] == 2
    assert resp.json()["pagination"]["page_size"] == 10
