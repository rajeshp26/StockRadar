#!/usr/bin/env python3
"""Runtime probe for the E2E split-DB router. Prints no credentials or row data."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKDIR = Path(__file__).resolve().parent
REAL_WORKDIR = ROOT / "backend"
ROUTER = "http://127.0.0.1:55430"


def status(workdir: Path) -> dict:
    result = subprocess.run(
        [
            "powershell.exe", "-NoProfile", "-Command",
            "& supabase status --workdir '" + str(workdir) + "' -o json",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise SystemExit("ROUTER_PROBE_STACK_UNAVAILABLE=" + str(workdir.name))
    try:
        return json.loads(result.stdout)
    except ValueError:
        raise SystemExit("ROUTER_PROBE_STATUS_UNREADABLE=" + str(workdir.name))


def request(method: str, path: str, apikey: str, body: dict | None = None) -> int:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "apikey": apikey,
        "Authorization": "Bearer " + apikey,
        "Content-Type": "application/json",
        "User-Agent": "stockerpro-e2e-router-probe/1",
    }
    req = urllib.request.Request(ROUTER + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            response.read()
            return response.getcode()
    except urllib.error.HTTPError as exc:
        exc.read()
        return exc.code


def main() -> int:
    real = status(REAL_WORKDIR)
    test = status(WORKDIR)
    logs = WORKDIR / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / "router-probe.decisions.log"
    log_path.write_text("", encoding="utf-8")

    split_env = {
        "E2E_REAL_SUPABASE_URL": str(real["API_URL"]).rstrip("/"),
        "E2E_REAL_SUPABASE_SERVICE_KEY": str(real["SERVICE_ROLE_KEY"]),
        "E2E_REAL_SUPABASE_ANON_KEY": str(real["ANON_KEY"]),
        "E2E_TEST_SUPABASE_URL": str(test["API_URL"]).rstrip("/"),
        "E2E_TEST_SUPABASE_SERVICE_KEY": str(test["SERVICE_ROLE_KEY"]),
        "E2E_TEST_SUPABASE_ANON_KEY": str(test["ANON_KEY"]),
        "E2E_DB_ROUTER_LOG": str(log_path),
        "SUPABASE_URL": "http://127.0.0.1:55430",
        "SUPABASE_SERVICE_ROLE_KEY": str(test["SERVICE_ROLE_KEY"]),
        "SUPABASE_JWT_SECRET": str(test["JWT_SECRET"]),
        "JWT_ISSUER": "http://localhost:55421/auth/v1",
        "NEXT_PUBLIC_SUPABASE_URL": "http://localhost:55430",
        "NEXT_PUBLIC_SUPABASE_ANON_KEY": str(test["ANON_KEY"]),
        "E2E_BASE_URL": "http://localhost:3100",
        "E2E_HEALTH_URL": "http://127.0.0.1:8101/health",
        "E2E_FACTORY_URL": "http://127.0.0.1:8101",
        "E2E_FACTORY_TOKEN": "router-probe-token",
        "E2E_TEST_EMAIL": "router-probe@example.invalid",
        "E2E_TEST_PASSWORD": "router-probe-password",
        "E2E_RUN_ID": "router-probe",
    }
    child_env = os.environ.copy()
    child_env.update(split_env)
    stdout = (logs / "router-probe.stdout.log").open("wb")
    stderr = (logs / "router-probe.stderr.log").open("wb")
    proc = subprocess.Popen(
        [sys.executable, str(WORKDIR / "db_router.py")],
        cwd=WORKDIR,
        env=child_env,
        stdout=stdout,
        stderr=stderr,
    )
    try:
        for _ in range(80):
            try:
                with urllib.request.urlopen(ROUTER + "/__router_health", timeout=1) as response:
                    health = json.loads(response.read().decode("utf-8"))
                break
            except Exception:  # noqa: BLE001 - retry while router starts
                time.sleep(0.1)
        else:
            print("ROUTER_PROBE_HEALTH_FAILED")
            return 3

        apikey = str(test["SERVICE_ROLE_KEY"])
        get_status = request("GET", "/rest/v1/companies?select=company_id&limit=1", apikey)
        post_status = request(
            "POST",
            "/rest/v1/__router_probe_nonexistent__",
            apikey,
            {"probe": True},
        )
        probe_env = os.environ.copy()
        probe_env.update(split_env)
        preflight = subprocess.run(
            [sys.executable, str(WORKDIR / "preflight.py")],
            cwd=ROOT,
            env=probe_env,
            text=True,
            capture_output=True,
            timeout=30,
        )
        decisions = [line for line in log_path.read_text(encoding="utf-8").splitlines() if line.startswith("ROUTER ")]
        unsafe_real = [
            line for line in decisions
            if "target=real" in line and any(m in line for m in ("method=POST", "method=PUT", "method=PATCH", "method=DELETE"))
        ]
        summary = {
            "health": health,
            "get_real_status": get_status,
            "post_test_status": post_status,
            "read_real_count": sum("target=real" in line and "method=GET" in line for line in decisions),
            "write_test_count": sum("target=test" in line and "method=POST" in line for line in decisions),
            "unsafe_real_count": len(unsafe_real),
            "preflight_rc": preflight.returncode,
            "preflight_message": preflight.stdout.strip() or preflight.stderr.strip(),
            "secret_values_printed": False,
        }
        print(json.dumps(summary, sort_keys=True))
        ok = (
            get_status == 200
            and post_status in (400, 404)
            and not unsafe_real
            and preflight.returncode == 0
        )
        return 0 if ok else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        stdout.close()
        stderr.close()


if __name__ == "__main__":
    raise SystemExit(main())
