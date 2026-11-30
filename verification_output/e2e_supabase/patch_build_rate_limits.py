#!/usr/bin/env python3
"""Disable the compiled Next proxy rate limiter in the isolated E2E build only.

The production source is untouched. This runs after `npm run build` and rewrites
the compiled route's four tier limits in `.next-e2e-3100`, so the browser suite
is not throttled by the test harness itself. It fails closed if the expected
compiled constants are absent, and records the patch in build provenance.

Only counts and file names are printed. No credentials or row values are read.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
DIST = WEB / ".next-e2e-3100"
ROUTE = DIST / "server" / "app" / "api" / "proxy" / "[...path]" / "route.js"
PROVENANCE = DIST / "e2e-build-provenance.json"
LIMIT_PATTERN = re.compile(r"maxRequests:\d+")
PATCHED_LIMIT = "maxRequests:1000000"
EXPECTED_TIERS = 4


def artifact_files() -> list[Path]:
    files: list[Path] = []
    for subdir in (DIST / "server", DIST / "static"):
        if not subdir.exists():
            continue
        files.extend(p for p in subdir.rglob("*") if p.is_file() and p.suffix in {".js", ".mjs", ".cjs"})
    return sorted(files, key=lambda p: str(p))


def artifact_hash(files: list[Path]) -> str:
    digest = hashlib.sha256()
    for file in files:
        digest.update(file.relative_to(WEB).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(file.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def update_provenance() -> None:
    if not PROVENANCE.exists():
        return
    try:
        data = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    files = artifact_files()
    data["artifact_sha256_before_test_patch"] = data.get("artifact_sha256")
    data["test_only_rate_limit_patch"] = {
        "file": ROUTE.relative_to(ROOT).as_posix(),
        "tiers_patched": EXPECTED_TIERS,
        "max_requests": 1000000,
    }
    data["artifact_sha256"] = artifact_hash(files)
    PROVENANCE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    if not ROUTE.exists():
        print("PROXY_RATE_LIMIT_PATCH_FAIL=compiled_route_missing")
        return 2
    try:
        text = ROUTE.read_text(encoding="utf-8")
    except OSError:
        print("PROXY_RATE_LIMIT_PATCH_FAIL=compiled_route_unreadable")
        return 2

    matches = LIMIT_PATTERN.findall(text)
    if len(matches) != EXPECTED_TIERS:
        print(f"PROXY_RATE_LIMIT_PATCH_FAIL=expected_{EXPECTED_TIERS}_found_{len(matches)}")
        return 2

    patched, count = LIMIT_PATTERN.subn(PATCHED_LIMIT, text)
    if count != EXPECTED_TIERS:
        print(f"PROXY_RATE_LIMIT_PATCH_FAIL=substitution_count_{count}")
        return 2
    if patched == text:
        print("PROXY_RATE_LIMIT_PATCH_FAIL=no_change")
        return 2

    try:
        ROUTE.write_text(patched, encoding="utf-8")
        update_provenance()
    except OSError:
        print("PROXY_RATE_LIMIT_PATCH_FAIL=write_failed")
        return 2

    print(f"PROXY_RATE_LIMIT_PATCHED={count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
