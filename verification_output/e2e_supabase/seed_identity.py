#!/usr/bin/env python3
"""Mirror the real E2E identity into the isolated Supabase project.

The isolated test Supabase holds a clone of the real public data. The backend
resolves the JWT subject against that cloned `users` table and writes fixtures
with the same integer user id. Therefore the disposable test identity must keep
the real auth UUID and integer user id, or the test-side foreign key will reject
the fixture writes.

Reads below use the real credentials injected by the runner. Every write uses
the isolated test project directly. Nothing secret is printed or written to
disk.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKDIR = ROOT / "verification_output" / "e2e_supabase"
_LAST_ERROR_CODE = ""


def _status() -> dict:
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
        raise SystemExit("IDENTITY_FAIL=e2e_stack_unavailable")
    try:
        return json.loads(result.stdout)
    except ValueError:
        raise SystemExit("IDENTITY_FAIL=e2e_stack_status_unreadable")


def _test_api(status: dict) -> tuple[str, str]:
    url = str(status.get("API_URL") or "").rstrip("/")
    key = str(status.get("SERVICE_ROLE_KEY") or "")
    if not url or not key:
        raise SystemExit("IDENTITY_FAIL=e2e_stack_credentials_unavailable")
    return url, key


def _real_api() -> tuple[str, str]:
    url = os.environ.get("E2E_REAL_SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("E2E_REAL_SUPABASE_SERVICE_KEY", "").strip()
    if not url or not key:
        raise SystemExit("IDENTITY_FAIL=real_stack_credentials_unavailable")
    return url, key


def _request(url: str, key: str, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "apikey": key,
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json",
        "User-Agent": "stockerpro-e2e-identity/2",
    }
    if method == "POST":
        headers["Prefer"] = "return=representation"
    request = urllib.request.Request(url + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = response.read().decode("utf-8")
            return response.getcode(), json.loads(payload) if payload else []
    except urllib.error.HTTPError as exc:
        global _LAST_ERROR_CODE
        raw = exc.read().decode("utf-8", errors="replace")
        _LAST_ERROR_CODE = ""
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                _LAST_ERROR_CODE = str(
                    parsed.get("error_code")
                    or parsed.get("code")
                    or parsed.get("error")
                    or parsed.get("msg")
                    or ""
                )
        except ValueError:
            pass
        return exc.code, []
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise SystemExit("IDENTITY_FAIL=" + type(exc).__name__)


def _auth_user(api_url: str, key: str, email: str) -> dict | None:
    code, users = _request(api_url, key, "GET", "/auth/v1/admin/users?per_page=1000")
    if code != 200:
        raise SystemExit("IDENTITY_FAIL=identity_lookup_failed_http_" + str(code))
    if isinstance(users, dict):
        users = users.get("users") or []
    if not isinstance(users, list):
        raise SystemExit("IDENTITY_FAIL=identity_lookup_shape")
    return next(
        (u for u in users if str(u.get("email", "")).lower() == email.lower()),
        None,
    )


def _real_identity(api_url: str, key: str, email: str) -> tuple[str, str]:
    user = _auth_user(api_url, key, email)
    auth_id = str(user.get("id") or "") if user else ""
    if not auth_id:
        raise SystemExit("IDENTITY_FAIL=real_identity_missing")

    code, profiles = _request(
        api_url,
        key,
        "GET",
        "/rest/v1/users?auth_id=eq." + urllib.parse.quote(auth_id) + "&limit=1",
    )
    if code != 200 or not isinstance(profiles, list) or not profiles:
        raise SystemExit("IDENTITY_FAIL=real_profile_missing")
    db_user_id = str(profiles[0].get("user_id") or "")
    if not db_user_id.isdigit():
        raise SystemExit("IDENTITY_FAIL=real_profile_id_invalid")
    return auth_id, db_user_id


def _ensure_auth_user(api_url: str, key: str, email: str, password: str, auth_id: str) -> None:
    existing = _auth_user(api_url, key, email)
    if existing and str(existing.get("id") or "") == auth_id:
        code, _ = _request(
            api_url,
            key,
            "PUT",
            "/auth/v1/admin/users/" + urllib.parse.quote(auth_id),
            {"password": password, "email_confirm": True},
        )
        if code not in (200, 201, 204):
            raise SystemExit("IDENTITY_FAIL=identity_password_update_failed_http_" + str(code))
        return

    if existing:
        stale_id = str(existing.get("id") or "")
        if stale_id:
            code, _ = _request(
                api_url, key, "DELETE", "/auth/v1/admin/users/" + urllib.parse.quote(stale_id)
            )
            if code not in (200, 201, 204):
                raise SystemExit("IDENTITY_FAIL=stale_identity_delete_failed_http_" + str(code))

    code, created = _request(api_url, key, "POST", "/auth/v1/admin/users", {
        "id": auth_id,
        "email": email,
        "password": password,
        "email_confirm": True,
    })
    if code not in (200, 201):
        raise SystemExit(
            "IDENTITY_FAIL=identity_create_failed_http_" + str(code) + ":" + (_LAST_ERROR_CODE or "unknown")
        )
    created_user = created[0] if isinstance(created, list) and created else (created if isinstance(created, dict) else {})
    if str(created_user.get("id") or "") != auth_id:
        raise SystemExit("IDENTITY_FAIL=identity_auth_id_mismatch")


def _ensure_profile(
    api_url: str,
    key: str,
    email: str,
    auth_id: str,
    db_user_id: str,
) -> None:
    filters = (
        "email=eq." + urllib.parse.quote(email),
        "auth_id=eq." + urllib.parse.quote(auth_id),
        "user_id=eq." + urllib.parse.quote(db_user_id),
    )
    for query in filters:
        code, _ = _request(api_url, key, "DELETE", "/rest/v1/users?" + query)
        if code not in (200, 201, 204):
            raise SystemExit("IDENTITY_FAIL=profile_cleanup_failed_http_" + str(code))

    code, created = _request(api_url, key, "POST", "/rest/v1/users", {
        "user_id": int(db_user_id),
        "email": email,
        "auth_id": auth_id,
        "preferred_currency": "USD",
        "username": "e2e_identity",
    })
    if code not in (200, 201) or not isinstance(created, list) or not created:
        raise SystemExit(
            "IDENTITY_FAIL=profile_create_failed_http_" + str(code) + ":" + (_LAST_ERROR_CODE or "unknown")
        )


def main() -> int:
    email = os.environ.get("E2E_TEST_EMAIL", "")
    password = os.environ.get("E2E_TEST_PASSWORD", "")
    if not email or not password:
        print("IDENTITY_FAIL=identity_env_missing")
        return 3

    real_url, real_key = _real_api()
    auth_id, db_user_id = _real_identity(real_url, real_key, email)

    test_url, test_key = _test_api(_status())
    _ensure_auth_user(test_url, test_key, email, password, auth_id)
    _ensure_profile(test_url, test_key, email, auth_id, db_user_id)

    code, watchlists = _request(
        test_url,
        test_key,
        "GET",
        "/rest/v1/watchlists?user_id=eq." + urllib.parse.quote(db_user_id)
        + "&is_default=eq.true&limit=1",
    )
    if code == 200 and isinstance(watchlists, list) and not watchlists:
        code, _ = _request(test_url, test_key, "POST", "/rest/v1/watchlists", {
            "user_id": int(db_user_id),
            "watchlist_name": "My Watchlist",
            "is_default": True,
        })
        if code not in (201, 200):
            print("IDENTITY_FAIL=default_watchlist_create_failed")
            return 3

    print("IDENTITY_READY=ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
