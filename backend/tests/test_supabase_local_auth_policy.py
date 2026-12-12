"""X-10 regression: local Supabase config must not model a weak auth posture.

`backend/supabase/config.toml` configures the CLI stack only, but it is the
template developers copy when provisioning hosted environments. Weak values
here have repeatedly been mirrored to real projects.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parents[2] / "backend" / "supabase" / "config.toml"
_DURATION = re.compile(r"^(\d+)(s|m|h)$")


def _seconds(value: str) -> int:
    match = _DURATION.match(value)
    assert match, f"unsupported duration: {value!r}"
    amount, unit = int(match.group(1)), match.group(2)
    return amount * {"s": 1, "m": 60, "h": 3600}[unit]


def _config() -> dict:
    return tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def test_password_policy_is_hardened():
    auth = _config()["auth"]
    assert auth["minimum_password_length"] >= 8
    assert auth["password_requirements"] == "lower_upper_letters_digits_symbols"


def test_email_policy_requires_confirmation_and_secure_changes():
    email = _config()["auth"]["email"]
    assert email["enable_confirmations"] is True
    assert email["secure_password_change"] is True
    assert _seconds(email["max_frequency"]) >= 60


def test_totp_mfa_can_be_enrolled_and_verified():
    totp = _config()["auth"]["mfa"]["totp"]
    assert totp["enroll_enabled"] is True
    assert totp["verify_enabled"] is True


def test_config_states_it_is_local_only_and_leaves_captcha_opt_in():
    raw = CONFIG_PATH.read_text(encoding="utf-8")
    assert "LOCAL DEVELOPMENT ONLY" in raw
    assert "# [auth.captcha]" in raw
