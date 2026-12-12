"""BE-02 regression: credentialed CORS must use exact origins and explicit verbs."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from config import Settings

_REQUIRED = {
    "SUPABASE_URL": "https://example.supabase.co",
    "SUPABASE_SERVICE_ROLE_KEY": "sb_secret_placeholder_0123456789",
    "SUPABASE_JWT_SECRET": "x" * 32,
}


def _settings(**overrides):
    return Settings.model_validate({**_REQUIRED, **overrides})


def test_default_origins_contain_no_wildcards():
    for environment in ("development", "production"):
        origins = _settings(ENVIRONMENT=environment).allowed_origins
        assert origins
        assert all("*" not in origin for origin in origins)


def test_exact_preview_origin_is_accepted():
    origin = "https://app-abc123.cloudworkstations.dev"
    settings = _settings(CORS_EXTRA_ORIGINS=[origin])
    assert origin in settings.allowed_origins
    assert settings.allowed_origins.count(origin) == 1


@pytest.mark.parametrize(
    "origin",
    [
        "https://9000-*.cloudworkstations.dev",
        "*",
        "https://example.com/path",
        "ftp://example.com",
        "not-an-origin",
    ],
)
def test_wildcard_or_malformed_origin_is_rejected(origin):
    with pytest.raises(ValidationError):
        _settings(CORS_EXTRA_ORIGINS=[origin])


def test_app_cors_middleware_is_explicit():
    from main import app

    cors = [m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware"]
    assert len(cors) == 1
    options = getattr(cors[0], "options", None) or getattr(cors[0], "kwargs", {})
    assert options["allow_credentials"] is True
    assert "*" not in options["allow_methods"]
    assert "*" not in options["allow_headers"]
    assert "GET" in options["allow_methods"]
    assert "X-CSRF-Token" in options["allow_headers"]
