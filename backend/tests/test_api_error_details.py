"""BE-13 regression: HTTP error details must be stable and non-diagnostic.

Server-side logs keep the real exception (with traceback); clients receive only
a fixed message. The sentinel below is a synthetic value, never a real secret.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import HTTPException

import api.portfolio as portfolio
import api.super_investors as super_investors
import api.users as users

SENTINEL = "SENTINEL_BE13_DB_DIAGNOSTIC"


def _boom(*_args, **_kwargs):
    raise RuntimeError(SENTINEL + " table failure")


def _detail(exc_info) -> str:
    return str(exc_info.value.detail)


def test_sync_user_hides_database_diagnostic(monkeypatch):
    monkeypatch.setattr(users.supabase, "table", _boom)
    with pytest.raises(HTTPException) as exc_info:
        users.sync_user(
            users.UserSync(email="user@example.test", username="tester"),
            {"sub": "auth-123"},
        )
    assert exc_info.value.status_code == 500
    assert _detail(exc_info) == "Failed to sync user profile."
    assert SENTINEL not in _detail(exc_info)


def test_get_profile_hides_database_diagnostic(monkeypatch):
    monkeypatch.setattr(users.supabase, "table", _boom)
    with pytest.raises(HTTPException) as exc_info:
        users.get_current_user_profile({"sub": "auth-123"})
    assert exc_info.value.status_code == 500
    assert _detail(exc_info) == "Failed to fetch user profile."
    assert SENTINEL not in _detail(exc_info)


def test_update_profile_hides_database_diagnostic(monkeypatch):
    monkeypatch.setattr(users.supabase, "table", _boom)
    with pytest.raises(HTTPException) as exc_info:
        users.update_current_user_profile(
            users.UserProfileUpdate(first_name="Changed"), {"sub": "auth-123"}
        )
    assert exc_info.value.status_code == 500
    assert _detail(exc_info) == "Failed to update user profile."
    assert SENTINEL not in _detail(exc_info)


async def test_super_investor_history_hides_provider_diagnostic(monkeypatch):
    monkeypatch.setattr(super_investors.supabase, "table", _boom)
    with pytest.raises(HTTPException) as exc_info:
        await super_investors.get_super_investors_history("AAPL")
    assert exc_info.value.status_code == 500
    assert _detail(exc_info) == "Failed to fetch super investor history."
    assert SENTINEL not in _detail(exc_info)


@pytest.mark.parametrize(
    "relative_path",
    [
        "api/users.py",
        "api/super_investors.py",
        "api/portfolio.py",
    ],
)
def test_no_raw_exception_text_in_http_details(relative_path):
    """Guard every error site in the three audited API modules, not just one."""
    backend_root = Path(users.__file__).resolve().parent.parent
    source = (backend_root / relative_path).read_text(encoding="utf-8")
    offenders = [
        line.strip()
        for line in source.splitlines()
        if "HTTPException(" in line and (
            "detail=str(e)" in line or re.search(r"detail=f[\"'][^\"']*\{e\}", line)
        )
    ]
    assert not offenders, f"{relative_path} still returns raw exception text"
