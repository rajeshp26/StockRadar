"""API-002: feature-flagged, token-guarded E2E fixture factory.

The route is always registered but returns 404 unless the injected flag and token
are present and the environment is not production. Responses follow the generated
API-002 contract exactly; credentials and identity values are never returned.
"""
from __future__ import annotations

import hmac
import logging
import os
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from typing_extensions import TypedDict as RuntimeTypedDict

from application.services.e2e_fixture_service import (
    E2EFixtureService,
    FixtureUnavailable,
    InvalidRunId,
    validate_run_id,
)
from config import settings
from database import supabase

# Generated contract modules live at the repository root, while uvicorn imports
# this package with backend/ as cwd. Add that root once so the boundary always
# validates against the generated module, not a hand-written copy.
_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.backend.contracts.api_002 import (  # noqa: E402
    BootstrapRequest,
    FixtureManifest,
    ValidationError,
)

logger = logging.getLogger(__name__)
router = APIRouter()

# The generator emits typing.TypedDict, which Pydantic refuses to validate on
# Python < 3.12. Rebuild the runtime validator from the generated annotations so
# the contract module remains the single source of truth for field shapes.
_BOOTSTRAP_ADAPTER = TypeAdapter(
    RuntimeTypedDict("BootstrapRequestContract", dict(BootstrapRequest.__annotations__))
)
_MANIFEST_ADAPTER = TypeAdapter(
    RuntimeTypedDict("FixtureManifestContract", dict(FixtureManifest.__annotations__))
)


def _error(status_code: int, code: str) -> JSONResponse:
    payload = {"error": code}
    allowed = set(ValidationError.__annotations__)
    if set(payload) - allowed or "error" not in allowed:
        # A contract violation in the error envelope is a programming error;
        # never widen the response to include internal detail.
        raise RuntimeError("API-002 error envelope violates generated contract")
    return JSONResponse(status_code=status_code, content=payload)


def _guard(request: Request) -> JSONResponse | None:
    """Fail closed before any fixture work or identity lookup happens."""
    configured_token = os.environ.get("E2E_FACTORY_TOKEN", "")
    fixture_email = os.environ.get("E2E_TEST_EMAIL", "")
    if (
        not settings.ENABLE_E2E_FIXTURE_FACTORY
        or settings.is_production
        or not configured_token
        or not fixture_email
    ):
        return _error(404, "fixture_factory_disabled")

    supplied = request.headers.get("X-E2E-Token", "")
    if not supplied or not hmac.compare_digest(supplied, configured_token):
        return _error(401, "invalid_e2e_token")
    return None


def _service() -> E2EFixtureService:
    return E2EFixtureService(supabase, email=os.environ["E2E_TEST_EMAIL"])


def _validated_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    if set(manifest) != set(FixtureManifest.__annotations__):
        raise RuntimeError("API-002 manifest fields violate generated contract")
    try:
        return dict(_MANIFEST_ADAPTER.validate_python(manifest, strict=True))
    except PydanticValidationError as exc:
        raise RuntimeError("API-002 manifest violates generated contract") from exc


@router.post("/test-fixtures/bootstrap")
async def bootstrap_fixtures(request: Request) -> JSONResponse:
    denied = _guard(request)
    if denied is not None:
        return denied

    try:
        body: Any = await request.json()
    except (ValueError, UnicodeDecodeError):
        return _error(422, "invalid_bootstrap_request")
    if not isinstance(body, dict) or set(body) != set(BootstrapRequest.__annotations__):
        return _error(422, "invalid_bootstrap_request")
    try:
        payload = _BOOTSTRAP_ADAPTER.validate_python(body, strict=True)
    except PydanticValidationError:
        return _error(422, "invalid_bootstrap_request")

    try:
        run_id = validate_run_id(payload["run_id"])
    except InvalidRunId:
        return _error(422, "invalid_run_id")

    try:
        manifest = _service().bootstrap(run_id)
    except FixtureUnavailable:
        # No detail: the failure may name a missing identity or catalog row.
        return _error(404, "fixture_unavailable")
    return JSONResponse(status_code=201, content=_validated_manifest(manifest))


@router.delete("/test-fixtures/bootstrap/{run_id}")
async def delete_fixtures(run_id: str, request: Request) -> Response:
    denied = _guard(request)
    if denied is not None:
        return denied
    try:
        safe_run_id = validate_run_id(run_id)
    except InvalidRunId:
        return _error(404, "run_not_found")
    try:
        deleted = _service().delete_run(safe_run_id)
    except FixtureUnavailable:
        return _error(404, "fixture_unavailable")
    if not deleted:
        return _error(404, "run_not_found")
    return Response(status_code=204)
