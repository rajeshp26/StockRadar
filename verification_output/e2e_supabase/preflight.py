#!/usr/bin/env python3
"""Fail-closed guard: refuse E2E work unless the isolated test stack is selected.

The running app/backend must point only at the isolated local Supabase test
project. The real Supabase is used only by setup scripts to clone baseline data.
No secret value is printed. A mismatch returns exit 3.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKDIR = ROOT / "verification_output" / "e2e_supabase"
EXPECTED_TEST_APIS = {"http://127.0.0.1:55421", "http://localhost:55421"}
EXPECTED_TEST_ISSUER = "http://localhost:55421/auth/v1"
EXPECTED_BASE = "http://localhost:3100"
# Browser-facing Supabase goes through a test-only same-origin gateway because
# the production CSP does not allow the isolated Supabase port. The gateway
# must still forward to the isolated test DB, never to the real one.
EXPECTED_BROWSER_GATEWAY = "http://localhost:3100"
EXPECTED_FRONTEND_UPSTREAM = "http://127.0.0.1:3101"
EXPECTED_HEALTH = "http://127.0.0.1:8101/health"
EXPECTED_FACTORY = "http://127.0.0.1:8101"


def _status() -> dict | None:
    result = subprocess.run(
        [
            "powershell.exe", "-NoProfile", "-Command",
            "& supabase status --workdir '" + str(WORKDIR) + "' -o json",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=30,
    )
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except ValueError:
        return None


def main() -> int:
    env = os.environ
    mismatches = []

    supabase_url = env.get("SUPABASE_URL", "").rstrip("/")
    public_url = env.get("NEXT_PUBLIC_SUPABASE_URL", "").rstrip("/")
    if supabase_url not in EXPECTED_TEST_APIS:
        mismatches.append("supabase_url")
    if public_url not in EXPECTED_TEST_APIS | {EXPECTED_BROWSER_GATEWAY}:
        mismatches.append("public_supabase_url")
    if public_url == EXPECTED_BROWSER_GATEWAY:
        gateway_upstream = env.get("E2E_BROWSER_SUPABASE_UPSTREAM", "").rstrip("/")
        if gateway_upstream not in EXPECTED_TEST_APIS:
            mismatches.append("gateway_upstream")
        if env.get("E2E_FRONTEND_UPSTREAM", "").rstrip("/") != EXPECTED_FRONTEND_UPSTREAM:
            mismatches.append("gateway_frontend_upstream")
        try:
            jwk = json.loads(env.get("SUPABASE_JWT_JWK", ""))
            if jwk.get("kty") != "EC" or jwk.get("crv") != "P-256":
                raise ValueError("unexpected JWK")
        except (ValueError, AttributeError):
            mismatches.append("test_jwt_jwk")
    if env.get("E2E_BASE_URL", "").rstrip("/") != EXPECTED_BASE:
        mismatches.append("base_url")
    if env.get("E2E_HEALTH_URL", "").rstrip("/") != EXPECTED_HEALTH:
        mismatches.append("health_url")
    factory = env.get("E2E_FACTORY_URL", "").strip().rstrip("/")
    if factory and factory != EXPECTED_FACTORY:
        mismatches.append("factory_url")
    if factory and not env.get("E2E_FACTORY_TOKEN", ""):
        mismatches.append("factory_token_missing")
    if env.get("JWT_ISSUER", "").rstrip("/") != EXPECTED_TEST_ISSUER:
        mismatches.append("jwt_issuer")

    status = _status()
    if status is None:
        mismatches.append("stack_unavailable")
    else:
        pairs = (
            ("SUPABASE_SERVICE_ROLE_KEY", "SERVICE_ROLE_KEY"),
            ("SUPABASE_JWT_SECRET", "JWT_SECRET"),
            ("NEXT_PUBLIC_SUPABASE_ANON_KEY", "ANON_KEY"),
        )
        for env_name, status_name in pairs:
            expected = str(status.get(status_name) or "")
            supplied = env.get(env_name, "")
            if not expected or supplied != expected:
                mismatches.append(env_name.lower() + "_mismatch")

    if mismatches:
        print("UNVERIFIABLE — E2E fixture not ready: preflight_mismatch:" + ",".join(mismatches))
        return 3
    print("PREFLIGHT_OK=isolated_test_db")
    return 0


if __name__ == "__main__":
    sys.exit(main())
