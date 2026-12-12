"""I1c -- no credential literals in scripts; credentials come from the environment.

The two local-migration scripts were gitignored solely because they embedded a
Supabase service key, a real account password and user emails. Professional
handling: read every secret from the environment (as ``backup_cloud.py`` already
does), keep no secret in the source, and track the scrubbed scripts.

Contract:

* neither script contains a service key, password or real email literal;
* ``migrate_auth_users.py`` loads the key and the user list from env vars and
  fails loudly (naming the missing vars) when they are absent;
* the two scripts are no longer listed in ``.gitignore`` (scrubbed == trackable).

The canary values are stored as SHA-256 digests, not as plaintext. A canary test
that embeds the very credentials it forbids is itself a credential leak (X-02).
Detection hashes candidate substrings of the source and compares them to the
digests, so reintroducing any of the original values still fails the test.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
SCRIPTS = BACKEND / "scripts"

# SHA-256 of the retired credential values. One-way: the secrets themselves are
# deliberately absent from the repository. Do not "restore" the plaintext here.
SECRET_DIGESTS = frozenset(
    {
        "c85debb55f2f204d868cc1552c42faa143b4c675f61363ab040dd50b5b5304cd",
        "7b949f9c1eb11645882da2691b57d9e62e7fa1944cf8de88269c1ada1fbeb19c",
        "685fa64dfe1e19ff18846714c8c036fa822f62d9c41b2812bd9f4e7ab99e6c3d",
        "a2465e84f917f5071fbcb6dcbdd82f855a9d73fb70e52537ce4799663427fba8",
        # Retired personal email and user UUID (X-11), also stored one-way.
        "da7dae958ba6b8fffdfaf5bfbcbd2064a138f163e541b1642dde087e52aceb68",
    }
)
_MIN_SECRET_LEN = 12
_MAX_SECRET_LEN = 128


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _contains_secret(source: str) -> bool:
    """True if any substring of ``source`` matches a retired credential digest."""
    for start in range(len(source)):
        for length in range(_MIN_SECRET_LEN, _MAX_SECRET_LEN + 1):
            end = start + length
            if end > len(source):
                break
            if _digest(source[start:end]) in SECRET_DIGESTS:
                return True
    return False


@pytest.mark.parametrize("script", ["import_local.py", "migrate_auth_users.py"])
def test_no_credential_literal_in_script(script):
    source = (SCRIPTS / script).read_text(encoding="utf-8")
    assert not _contains_secret(source), f"{script} still contains a credential literal"


@pytest.mark.parametrize(
    "relative_path",
    [
        "backend/scripts/backfill_super_investors.py",
        "backend/scripts/check_investors.py",
        "backend/scripts/comparison_table.py",
        "backend/scripts/profile_api_endpoints.py",
        "backend/scripts/test_search.py",
        "backend/scripts/ui_fix.py",
        "backend/tests/test_portfolio_api_latency.py",
    ],
)
def test_no_personal_identifier_literal_in_tracked_files(relative_path):
    """X-11 regression: identities must come from the environment, not source."""
    source = (REPO_ROOT / relative_path).read_text(encoding="utf-8")
    assert not _contains_secret(source), f"{relative_path} still contains a retired identifier"


def test_digest_canary_detects_a_reintroduced_secret(monkeypatch):
    """Prove the digest mechanism still catches a secret without storing one."""
    canary = "canary-" + "x" * 24
    # Patch the object this function actually resolves (top-level or `tests.` import).
    module = importlib.import_module(__name__)
    monkeypatch.setattr(module, "SECRET_DIGESTS", frozenset({_digest(canary)}))

    assert _contains_secret(f"prefix {canary} suffix")
    assert not _contains_secret("prefix with no retired credential")


def test_scripts_no_longer_gitignored():
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for script in ("backend/scripts/import_local.py", "backend/scripts/migrate_auth_users.py"):
        assert script not in gitignore, f"{script} still ignored after scrubbing"


def test_migrate_loads_credentials_from_env(monkeypatch):
    module = importlib.import_module("scripts.migrate_auth_users")
    users = [{"id": "u-1", "email": "someone@example.com", "password": "env-secret"}]
    monkeypatch.setenv("SUPABASE_LOCAL_SERVICE_ROLE_KEY", "env-service-key")
    monkeypatch.setenv("MIGRATE_AUTH_USERS_JSON", json.dumps(users))

    key, loaded = module.require_local_credentials()

    assert key == "env-service-key"
    assert loaded == users


def test_migrate_missing_credentials_fail_loudly(monkeypatch):
    module = importlib.import_module("scripts.migrate_auth_users")
    monkeypatch.delenv("SUPABASE_LOCAL_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("MIGRATE_AUTH_USERS_JSON", raising=False)

    with pytest.raises(SystemExit, match="SUPABASE_LOCAL_SERVICE_ROLE_KEY") as exc:
        module.require_local_credentials()

    assert "MIGRATE_AUTH_USERS_JSON" in str(exc.value)


# --- X-28: keep credentials out of future commits -----------------------------
# .env files are ignored, but an accidental literal in a tracked source file
# bypasses that. These checks run in the canonical backend gate and report only
# file:line — never the offending value. Format checks are O(n); the retired
# digest check above stays scoped to the files that historically held secrets
# because hashing every substring of every tracked file is too slow for a gate.

_SECRET_FORMATS = {
    "OpenRouter key": re.compile(r"\bsk-or-v1-[A-Za-z0-9_-]{12,}"),
    "Supabase service key": re.compile(r"\bsb_secret_[A-Za-z0-9_-]{12,}"),
}
_CREDENTIAL_NAMES = (
    "E2E_TEST_PASSWORD",
    "SUPABASE_SERVICE_ROLE_KEY",
    "OPEN_ROUTER_KEY",
    "OPENROUTER_API_KEY",
    "SUPABASE_JWT_SECRET",
)
_CREDENTIAL_ASSIGNMENT = re.compile(
    rf"(?im)^\s*(?:export\s+)?({'|'.join(_CREDENTIAL_NAMES)})\s*=\s*(?P<value>[^\s#]+)"
)
_PLACEHOLDER_TOKENS = (
    "your", "example", "placeholder", "dummy", "canary", "changeme", "replace",
    "os.", "getenv", "process.env", "test", "fake", "xxx", "todo", "none", "<", "${", "$",
)


def _tracked_files() -> list[str]:
    result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z"],
        check=True,
        capture_output=True,
    )
    return [name for name in result.stdout.decode("utf-8", "replace").split("\0") if name]


def _tracked_text(relative_path: str) -> str:
    if relative_path.endswith(".env.example") or relative_path.startswith("mobile/"):
        return ""
    try:
        return (REPO_ROOT / relative_path).read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return ""


def test_no_high_confidence_secret_format_in_tracked_files():
    offenders = []
    for relative in _tracked_files():
        text = _tracked_text(relative)
        for kind, pattern in _SECRET_FORMATS.items():
            if pattern.search(text):
                offenders.append(f"{relative}: {kind}")
    assert not offenders, f"tracked secret literal(s): {offenders}"


def test_no_long_credential_assignment_in_tracked_files():
    offenders = []
    for relative in _tracked_files():
        for match in _CREDENTIAL_ASSIGNMENT.finditer(_tracked_text(relative)):
            value = match.group("value").strip("\"'")
            if len(value) >= 24 and not any(
                token in value.lower() for token in _PLACEHOLDER_TOKENS
            ):
                offenders.append(f"{relative}: {match.group(1)}")
    assert not offenders, f"tracked credential assignment(s): {offenders}"


def test_secret_detectors_are_not_vacuous():
    """Prove both detectors fire on obvious fake literals (no real value used)."""
    fake_key = "sk-or-v1-" + "a" * 24
    fake_assignment = "E2E_TEST_PASSWORD=" + "b" * 24
    assert _SECRET_FORMATS["OpenRouter key"].search(fake_key)
    match = _CREDENTIAL_ASSIGNMENT.search(fake_assignment)
    assert match and len(match.group("value")) >= 24
