"""Signed, short-lived ``state`` for the SnapTrade connection portal.

The portal appends only ``?status=...&connection_id=...`` to ``customRedirect``
and echoes no opaque state (design §5.1), so this application's own state has to
ride inside the redirect URL as a query parameter and be verified on return.

The token is deliberately not a JWT: it never leaves this backend and carries
no header, so a compact ``v1.<payload>.<signature>`` envelope is enough. The
HMAC key is the SnapTrade consumer key — already a server-side secret — which
avoids inventing a second key with its own rotation story. Rotating the consumer
key invalidates at most the portals opened in the previous ten minutes.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

VERSION = "v1"
DEFAULT_TTL_SECONDS = 600


class StateError(Exception):
    pass


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _sign(signing_key: str, signed: str) -> str:
    digest = hmac.new(signing_key.encode(), signed.encode(), hashlib.sha256).digest()
    return _b64encode(digest)


def create_state(
    user_id: int,
    *,
    signing_key: str,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    now: int | None = None,
) -> str:
    issued_at = int(time.time() if now is None else now)
    payload = {
        "uid": int(user_id),
        "nonce": secrets.token_urlsafe(16),
        "iat": issued_at,
        "exp": issued_at + int(ttl_seconds),
    }
    encoded = _b64encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    )
    signed = f"{VERSION}.{encoded}"
    return f"{signed}.{_sign(signing_key, signed)}"


def verify_state(
    token: str | None,
    *,
    signing_key: str,
    now: int | None = None,
) -> dict[str, Any]:
    """Return the payload, or raise :class:`StateError` naming the failure."""
    if not token:
        raise StateError("missing_state")
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != VERSION:
        raise StateError("malformed_state")
    _, encoded, signature = parts
    signed = f"{VERSION}.{encoded}"
    if not hmac.compare_digest(_sign(signing_key, signed), signature):
        raise StateError("state_signature_mismatch")
    try:
        payload = json.loads(_b64decode(encoded))
    except Exception as exc:
        raise StateError("malformed_state") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("uid"), int):
        raise StateError("malformed_state")
    reference = int(time.time() if now is None else now)
    if int(payload.get("exp") or 0) < reference:
        raise StateError("state_expired")
    return payload
