#!/usr/bin/env python3
"""Assert the fixture manifest is ID-only and contains no identity values."""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = ("email", "password", "auth", "token", "user_id", "secret", "credential")


def walk_keys(value: object) -> list[str]:
    if isinstance(value, dict):
        keys: list[str] = []
        for key, child in value.items():
            keys.append(str(key))
            keys.extend(walk_keys(child))
        return keys
    if isinstance(value, list):
        return [key for item in value for key in walk_keys(item)]
    return []


def main() -> int:
    raw = os.environ.get("E2E_FIXTURE_MANIFEST") or "web/e2e/.auth/fixture.json"
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    payload = json.loads(path.read_text(encoding="utf-8"))
    required = {"version", "generated_at", "watchlists"}
    if not required.issubset(payload):
        print("MANIFEST_SHAPE_FAIL=missing_required_keys")
        return 1
    bad = [key for key in walk_keys(payload) if any(term in key.lower() for term in FORBIDDEN)]
    if bad:
        print("MANIFEST_SHAPE_FAIL=forbidden_key_present")
        return 1
    print("MANIFEST_SHAPE_OK=id_only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
