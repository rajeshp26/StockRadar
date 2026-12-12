"""BE-10 regression: JWT issuer validation and bounded JWKS staleness."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import jwt as pyjwt
import pytest
from fastapi import HTTPException

import auth
from config import settings

TEST_SECRET = "test-only-jwt-secret-at-least-20-chars"
TEST_ISSUER = "https://example.supabase.co/auth/v1"


def _token(**claims) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": "user-uuid",
        "aud": "authenticated",
        "iss": TEST_ISSUER,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
    }
    payload.update(claims)
    return pyjwt.encode(payload, TEST_SECRET, algorithm="HS256")


@pytest.fixture
def auth_settings(monkeypatch):
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", TEST_SECRET)
    monkeypatch.setattr(settings, "JWT_ISSUER", TEST_ISSUER)
    monkeypatch.setattr(settings, "JWT_REQUIRE_ISSUER", False)
    monkeypatch.setattr(settings, "JWKS_MAX_STALE_AGE_SECONDS", 7 * 24 * 3600)
    yield
    auth._jwks["keys"] = None
    auth._jwks["fetched"] = 0


def test_correct_issuer_is_accepted(auth_settings):
    assert auth.verify_jwt(_token())["sub"] == "user-uuid"


def test_wrong_issuer_is_rejected(auth_settings):
    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(_token(iss="https://evil.example.com/auth/v1"))
    assert exc.value.status_code == 401
    assert "unexpected issuer" in exc.value.detail


def test_loopback_host_alias_is_accepted(auth_settings, monkeypatch):
    monkeypatch.setattr(settings, "JWT_ISSUER", "http://localhost:54321/auth/v1")
    token = _token(iss="http://127.0.0.1:54321/auth/v1")
    assert auth.verify_jwt(token)["sub"] == "user-uuid"


def test_ipv6_loopback_alias_is_accepted(auth_settings, monkeypatch):
    monkeypatch.setattr(settings, "JWT_ISSUER", "http://localhost:54321/auth/v1")
    token = _token(iss="http://[::1]:54321/auth/v1")
    assert auth.verify_jwt(token)["sub"] == "user-uuid"


def test_loopback_port_mismatch_is_still_rejected(auth_settings, monkeypatch):
    monkeypatch.setattr(settings, "JWT_ISSUER", "http://localhost:54321/auth/v1")
    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(_token(iss="http://127.0.0.1:54322/auth/v1"))
    assert exc.value.status_code == 401
    assert "unexpected issuer" in exc.value.detail


def test_loopback_scheme_mismatch_is_still_rejected(auth_settings, monkeypatch):
    monkeypatch.setattr(settings, "JWT_ISSUER", "http://localhost:54321/auth/v1")
    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(_token(iss="https://localhost:54321/auth/v1"))
    assert exc.value.status_code == 401
    assert "unexpected issuer" in exc.value.detail


def test_loopback_path_mismatch_is_still_rejected(auth_settings, monkeypatch):
    monkeypatch.setattr(settings, "JWT_ISSUER", "http://localhost:54321/auth/v1")
    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(_token(iss="http://127.0.0.1:54321/auth/v2"))
    assert exc.value.status_code == 401
    assert "unexpected issuer" in exc.value.detail


def test_missing_issuer_is_rejected_in_strict_mode(auth_settings, monkeypatch):
    monkeypatch.setattr(settings, "JWT_REQUIRE_ISSUER", True)
    payload = pyjwt.decode(_token(), options={"verify_signature": False})
    payload.pop("iss")
    token = pyjwt.encode(payload, TEST_SECRET, algorithm="HS256")

    with pytest.raises(HTTPException) as exc:
        auth.verify_jwt(token)
    assert exc.value.status_code == 401
    assert "missing issuer" in exc.value.detail


def test_missing_issuer_is_accepted_in_legacy_mode(auth_settings):
    payload = pyjwt.decode(_token(), options={"verify_signature": False})
    payload.pop("iss")
    token = pyjwt.encode(payload, TEST_SECRET, algorithm="HS256")

    assert auth.verify_jwt(token)["sub"] == "user-uuid"


def test_issuer_defaults_to_supabase_auth_url(monkeypatch):
    monkeypatch.setattr(settings, "JWT_ISSUER", None)
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://project.supabase.co/")
    assert settings.jwt_issuer == "https://project.supabase.co/auth/v1"


def test_stale_jwks_within_cap_is_used(auth_settings):
    auth._jwks["keys"] = [{"kid": "some-kid"}]
    auth._jwks["fetched"] = time.time() - (auth.JWKS_CACHE_TTL + 60)

    with patch("auth.httpx.get", side_effect=Exception("network down")):
        with pytest.raises(HTTPException) as exc:
            auth._get_public_key("missing-kid")
    # Fell through to key lookup instead of failing closed on staleness.
    assert exc.value.status_code == 401


def test_stale_jwks_past_cap_fails_closed(auth_settings):
    max_age = settings.JWKS_MAX_STALE_AGE_SECONDS
    auth._jwks["keys"] = [{"kid": "some-kid"}]
    auth._jwks["fetched"] = time.time() - (max_age + 60)

    with patch("auth.httpx.get", side_effect=Exception("network down")):
        with pytest.raises(HTTPException) as exc:
            auth._get_public_key("some-kid")
    assert exc.value.status_code == 502
    assert exc.value.detail == "Authentication service unavailable"
