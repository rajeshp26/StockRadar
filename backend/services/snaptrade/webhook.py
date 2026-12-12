"""SnapTrade webhook verification and normalisation.

The vendor signs ``json.dumps(payload, separators=(",", ":"), sort_keys=True)``
with the **consumer key** and sends the base64 digest in the ``Signature``
header. ``webhookSecret`` is a deprecated payload field and is never the key.

Two schemas exist: API-key integrations (both phases of this design) receive the
API-key schema; OAuth applications receive ``oauth_v1``. The SDK only ships the
OAuth type, which is why the codebase must not infer the incoming schema from it.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

REASON_INVALID_JSON = "invalid_json"
REASON_SIGNATURE_MISMATCH = "signature_mismatch"
REASON_OUTSIDE_REPLAY_WINDOW = "outside_replay_window"
REASON_UNSUPPORTED_SCHEMA = "unsupported_schema"
REASON_MISSING_TIMESTAMP = "missing_timestamp"
REASON_OK = "ok"


@dataclass(frozen=True)
class VerifiedWebhook:
    ok: bool
    reason: str
    payload: dict[str, Any] | None = None
    schema: str | None = None
    payload_hash: str | None = None


def canonical_payload(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")


def compute_webhook_signature(payload: dict[str, Any], consumer_key: str) -> str:
    digest = hmac.new(
        consumer_key.encode("utf-8"), canonical_payload(payload), hashlib.sha256
    ).digest()
    return base64.b64encode(digest).decode()


def parse_event_timestamp(value: Any) -> datetime:
    if not value:
        raise ValueError("missing eventTimestamp")
    text = str(value)
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def normalise_payload(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Return ``(schema, normalised)``.

    ``normalised`` always exposes ``webhook_id``, ``client_id``, ``user_id``,
    ``event_type``, ``account_id`` and ``authorization_id`` so handlers never
    branch on the wire schema.
    """
    if payload.get("schemaVersion") == "oauth_v1":
        return "oauth_v1", {
            "webhook_id": payload["webhookId"],
            "client_id": payload["oauthClientId"],
            "user_id": payload["userId"],
            "event_type": payload["eventType"],
            "account_id": payload.get("accountId"),
            "authorization_id": payload.get("connectionId"),
        }
    if "schemaVersion" in payload:
        raise ValueError(payload["schemaVersion"])
    return "apikey", {
        "webhook_id": payload["webhookId"],
        "client_id": payload["clientId"],
        "user_id": payload["userId"],
        "event_type": payload["eventType"],
        "account_id": payload.get("accountId"),
        "authorization_id": payload.get("brokerageAuthorizationId"),
    }


def verify_webhook(
    raw_body: bytes | str,
    signature_header: str | None,
    consumer_key: str,
    *,
    tolerance_seconds: int = 300,
    now: datetime | None = None,
    expected_client_id: str | None = None,
) -> VerifiedWebhook:
    """Verify a delivery. Every failure is a named reason, never an exception.

    Callers must still return HTTP ``200`` on failure: a non-2xx makes the
    provider retry a body that can never become valid.
    """
    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, TypeError):
        return VerifiedWebhook(False, REASON_INVALID_JSON)
    if not isinstance(payload, dict):
        return VerifiedWebhook(False, REASON_INVALID_JSON)

    if not signature_header:
        return VerifiedWebhook(False, REASON_SIGNATURE_MISMATCH)

    expected = compute_webhook_signature(payload, consumer_key)
    if not hmac.compare_digest(expected, signature_header):
        return VerifiedWebhook(False, REASON_SIGNATURE_MISMATCH)

    try:
        timestamp = parse_event_timestamp(payload.get("eventTimestamp"))
    except ValueError:
        return VerifiedWebhook(False, REASON_MISSING_TIMESTAMP)

    reference = now or datetime.now(UTC)
    if abs((reference - timestamp).total_seconds()) > tolerance_seconds:
        return VerifiedWebhook(False, REASON_OUTSIDE_REPLAY_WINDOW)

    try:
        schema, normalised = normalise_payload(payload)
    except KeyError:
        return VerifiedWebhook(False, REASON_UNSUPPORTED_SCHEMA)
    except ValueError:
        return VerifiedWebhook(False, REASON_UNSUPPORTED_SCHEMA)

    if expected_client_id and normalised["client_id"] != expected_client_id:
        return VerifiedWebhook(False, "client_mismatch")

    # Hash the payload *as received*. Merging ``_normalised`` into it afterwards
    # would make the forensic hash depend on server-side enrichment, so the same
    # vendor body would hash differently across code versions.
    payload_hash = hashlib.sha256(canonical_payload(payload)).hexdigest()
    merged = {**payload, "_normalised": normalised}
    return VerifiedWebhook(True, REASON_OK, merged, schema, payload_hash)
