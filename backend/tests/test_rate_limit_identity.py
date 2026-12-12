"""BE-03 regression: rate-limit identity must ignore caller-supplied XFF."""

from __future__ import annotations

import pytest
from starlette.requests import Request

import dependencies


def _request(client_host: str | None, xff: str | None = None) -> Request:
    headers = []
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode("utf-8")))
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": headers,
        "client": (client_host, 12345) if client_host else None,
        "server": ("testserver", 80),
        "scheme": "http",
    }
    return Request(scope)


def test_proxy_headers_are_ignored_by_default(monkeypatch):
    monkeypatch.setattr(dependencies.settings, "TRUST_PROXY_HEADERS", False)
    request = _request("203.0.113.9", xff="1.1.1.1")

    assert dependencies.get_user_identifier(request) == "203.0.113.9"


@pytest.mark.parametrize(
    ("xff", "hops", "expected"),
    [
        ("198.51.100.1, 10.0.0.5", 1, "10.0.0.5"),
        ("198.51.100.1, 10.0.0.5", 2, "198.51.100.1"),
        ("198.51.100.1", 2, "203.0.113.9"),
    ],
)
def test_trusted_hop_count_selects_rightmost_entry(monkeypatch, xff, hops, expected):
    monkeypatch.setattr(dependencies.settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(dependencies.settings, "TRUSTED_PROXY_HOPS", hops)

    assert dependencies.get_user_identifier(_request("203.0.113.9", xff=xff)) == expected


def test_missing_xff_falls_back_to_peer(monkeypatch):
    monkeypatch.setattr(dependencies.settings, "TRUST_PROXY_HEADERS", True)
    assert dependencies.get_user_identifier(_request("203.0.113.9")) == "203.0.113.9"


def test_no_peer_and_no_xff_is_unknown(monkeypatch):
    monkeypatch.setattr(dependencies.settings, "TRUST_PROXY_HEADERS", False)
    assert dependencies.get_user_identifier(_request(None)) == "unknown"


def test_trusted_proxy_settings_are_validated():
    from pydantic import ValidationError

    from config import Settings

    with pytest.raises(ValidationError):
        Settings.model_validate(
            {
                "SUPABASE_URL": "https://example.supabase.co",
                "SUPABASE_SERVICE_ROLE_KEY": "sb_secret_placeholder_0123456789",
                "SUPABASE_JWT_SECRET": "x" * 32,
                "TRUSTED_PROXY_HOPS": 0,
            }
        )
