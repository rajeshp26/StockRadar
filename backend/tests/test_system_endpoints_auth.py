"""BE-01 regression: internal/system endpoints must not be anonymously readable."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

SYSTEM_PATHS = ("/internal/trace", "/scheduler/status")


@pytest.fixture
def client():
    from main import app

    # No lifespan: these tests exercise routing/auth only and must not start the
    # background price monitor or scheduler loops.
    return TestClient(app)


@pytest.mark.parametrize("path", SYSTEM_PATHS)
def test_system_endpoint_rejects_anonymous_request(client, path):
    response = client.get(path)
    assert response.status_code == 401, response.text


def test_internal_trace_allows_authenticated_request():
    from main import app
    from dependencies import get_current_user_dep

    original = app.dependency_overrides.get(get_current_user_dep)
    app.dependency_overrides[get_current_user_dep] = lambda: {"sub": "test-user"}
    try:
        response = TestClient(app).get("/internal/trace")
        assert response.status_code == 200, response.text
        assert "event_loop_lag_ms" in response.json()
    finally:
        if original is None:
            app.dependency_overrides.pop(get_current_user_dep, None)
        else:
            app.dependency_overrides[get_current_user_dep] = original
