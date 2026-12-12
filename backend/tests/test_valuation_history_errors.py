"""BE-06 regression: history endpoints must not turn failures into empty success.

A repository/network failure must surface as a 5xx, while a genuinely empty
history stays a normal ``200 {"symbol": ..., "items": []}`` response.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import api.valuations as valuations


def _request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 1234),
            "server": ("testserver", 80),
            "scheme": "http",
        }
    )


# (handler, repo method name, extra kwargs)
HISTORY_ENDPOINTS = [
    (valuations.get_rule1_history, "get_rule1_history", {}),
    (valuations.get_ddm_history, "get_ddm_history", {"variant": "gordon"}),
    (valuations.get_dcf_history, "get_dcf_history", {}),
    (
        valuations.get_owner_earnings_history,
        "get_owner_earnings_history",
        {},
    ),
    (
        valuations.get_residual_income_history,
        "get_residual_income_history",
        {},
    ),
]


def _service(repo_method: str, *, side_effect=None, return_value=None):
    service = MagicMock()
    repo = MagicMock()
    method = AsyncMock(side_effect=side_effect, return_value=return_value)
    setattr(repo, repo_method, method)
    service.repo = repo
    return service


async def _call(handler, repo_method, service, extra, symbol="AAPL"):
    # Bypass slowapi's limiter wrapper.
    return await handler.__wrapped__(
        _request(), symbol, valuation_service=service, **extra
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("handler,repo_method,extra", HISTORY_ENDPOINTS)
async def test_repo_failure_surfaces_as_500(handler, repo_method, extra):
    service = _service(repo_method, side_effect=RuntimeError("db offline"))

    with pytest.raises(HTTPException) as exc:
        await _call(handler, repo_method, service, extra)

    assert exc.value.status_code == 500
    assert exc.value.detail == "History read failed."


@pytest.mark.asyncio
@pytest.mark.parametrize("handler,repo_method,extra", HISTORY_ENDPOINTS)
async def test_genuinely_empty_history_still_returns_200(handler, repo_method, extra):
    service = _service(repo_method, return_value=[])

    result = await _call(handler, repo_method, service, extra)

    assert result == {"symbol": "AAPL", "items": []}


@pytest.mark.asyncio
@pytest.mark.parametrize("handler,repo_method,extra", HISTORY_ENDPOINTS)
async def test_invalid_symbol_is_not_swallowed_into_empty_success(
    handler, repo_method, extra
):
    service = _service(repo_method, return_value=[])

    with pytest.raises(HTTPException) as exc:
        await _call(handler, repo_method, service, extra, symbol="BAD@@@")

    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_non_empty_history_passes_through():
    service = _service("get_rule1_history", return_value=[{"id": 1}])

    result = await _call(
        valuations.get_rule1_history, "get_rule1_history", service, {}
    )

    assert result["items"] == [{"id": 1}]
