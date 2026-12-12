#!/usr/bin/env python3
"""Non-secret auth diagnostic for the isolated E2E Supabase project."""
from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKDIR = ROOT / "verification_output" / "e2e_supabase"


def status() -> dict:
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command",
         "& supabase status --workdir '" + str(WORKDIR) + "' -o json"],
        cwd=ROOT, text=True, capture_output=True, timeout=30,
    )
    return json.loads(result.stdout)


def main() -> int:
    info = status()
    admin_request = urllib.request.Request(
        str(info["API_URL"]).rstrip("/") + "/auth/v1/admin/users?per_page=1000",
        headers={
            "apikey": str(info["SERVICE_ROLE_KEY"]),
            "Authorization": "Bearer " + str(info["SERVICE_ROLE_KEY"]),
        },
    )
    with urllib.request.urlopen(admin_request, timeout=15) as response:
        users = json.loads(response.read().decode("utf-8"))
    if isinstance(users, dict):
        users = users.get("users") or []
    email = os.environ.get("E2E_TEST_EMAIL", "").lower()
    match = next((u for u in users if str(u.get("email", "")).lower() == email), None)
    print("USER_FOUND=" + str(bool(match)).lower())
    if match:
        print("EMAIL_CONFIRMED=" + str(bool(match.get("email_confirmed_at"))).lower())
        print("HAS_SENT_AT=" + str(bool(match.get("confirmation_sent_at"))).lower())

    payload = json.dumps({
        "email": os.environ.get("E2E_TEST_EMAIL", ""),
        "password": os.environ.get("E2E_TEST_PASSWORD", ""),
    }).encode("utf-8")
    info = status()
    request = urllib.request.Request(
        str(info["API_URL"]).rstrip("/") + "/auth/v1/token?grant_type=password",
        data=payload,
        headers={"apikey": str(info["ANON_KEY"]), "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            print("AUTH_RC=" + str(response.getcode()))
            return 0
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        detail = ""
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                detail = str(parsed.get("error_code") or parsed.get("code") or parsed.get("error") or "")
        except ValueError:
            pass
        print("AUTH_FAIL=http_" + str(exc.code) + ":" + (detail or "unknown"))
    except Exception as exc:  # noqa: BLE001
        print("AUTH_FAIL=" + type(exc).__name__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
