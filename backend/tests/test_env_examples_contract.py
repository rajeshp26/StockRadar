"""X-09 regression: example env files must document every required key.

A developer who copies an example file must get a configuration that the app
can actually validate. Optional keys may be commented, but required ones must
be active and present.
"""

from __future__ import annotations

import re
from pathlib import Path

from config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]
_KEY_LINE = re.compile(r"^\s*(?:#\s*)?([A-Z][A-Z0-9_]*)\s*=")


def _documented_keys(path: Path) -> set[str]:
    keys: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _KEY_LINE.match(line)
        if match:
            keys.add(match.group(1))
    return keys


def _active_keys(path: Path) -> set[str]:
    keys: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        match = _KEY_LINE.match(line)
        if match:
            keys.add(match.group(1))
    return keys


def test_backend_example_contains_all_required_settings():
    required = {
        name for name, field in Settings.model_fields.items() if field.is_required()
    }
    assert required, "Settings model has no required fields — contract is meaningless"
    missing = required - _active_keys(REPO_ROOT / "backend" / ".env.example")
    assert not missing, f"backend/.env.example is missing required keys: {sorted(missing)}"


def test_web_example_documents_runtime_environment_keys():
    # Keys read by web/src at runtime. Optional ones may be commented out, but
    # every one must appear so a deployer can discover it.
    expected = {
        "NEXT_PUBLIC_SUPABASE_URL",
        "NEXT_PUBLIC_SUPABASE_ANON_KEY",
        "NEXT_PUBLIC_API_URL",
        "BACKEND_ORIGIN",
        "PROXY_IDTOKEN_COOKIE",
        "PROXY_EXTRA_TOKEN_HEADERS",
        "PROXY_REQUIRE_AUTH",
        "SUPABASE_JWT_SECRET",
        "CSRF_SECRET",
        "UPSTASH_REDIS_REST_URL",
        "UPSTASH_REDIS_REST_TOKEN",
        "NEXT_PUBLIC_CSP_REPORT_ONLY",
    }
    documented = _documented_keys(REPO_ROOT / "web" / ".env.example")
    missing = expected - documented
    assert not missing, f"web/.env.example is missing documented keys: {sorted(missing)}"
