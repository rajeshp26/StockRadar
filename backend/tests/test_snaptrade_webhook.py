"""Webhook verification against both real vendor schemas (design §12, §15.2)."""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from services.snaptrade.webhook import (
    canonical_payload,
    compute_webhook_signature,
    normalise_payload,
    parse_event_timestamp,
    verify_webhook,
)

CONSUMER_KEY = "consumer-key-under-test"
NOW = datetime(2026, 12, 8, 12, 1, tzinfo=UTC)


def api_key_payload(**overrides):
    payload = {
        "webhookId": "wh-1",
        "clientId": "client-1",
        "userId": "user-1",
        "eventType": "ACCOUNT_HOLDINGS_UPDATED",
        "accountId": "account-1",
        "brokerageAuthorizationId": "auth-1",
        "eventTimestamp": "2026-12-08T12:00:00Z",
    }
    payload.update(overrides)
    return payload


def signed(payload, key=CONSUMER_KEY):
    return json.dumps(payload).encode("utf-8"), compute_webhook_signature(payload, key)


def test_api_key_delivery_is_accepted_and_normalised():
    payload = api_key_payload()
    body, signature = signed(payload)

    result = verify_webhook(body, signature, CONSUMER_KEY, now=NOW)

    assert result.ok and result.reason == "ok"
    assert result.schema == "apikey"
    assert result.payload["_normalised"] == {
        "webhook_id": "wh-1",
        "client_id": "client-1",
        "user_id": "user-1",
        "event_type": "ACCOUNT_HOLDINGS_UPDATED",
        "account_id": "account-1",
        "authorization_id": "auth-1",
    }
    # The forensic hash is over the wire body, before enrichment.
    assert result.payload_hash == hashlib.sha256(canonical_payload(payload)).hexdigest()
    # The enriched copy is returned to the caller, so hashing it must not be
    # confused with the wire hash (the D-4 defect).
    assert result.payload_hash != hashlib.sha256(canonical_payload(result.payload)).hexdigest()


def test_tampered_body_fails_the_signature():
    payload = api_key_payload()
    _, signature = signed(payload)
    tampered = api_key_payload(eventType="ACCOUNT_REMOVED")

    result = verify_webhook(json.dumps(tampered).encode(), signature, CONSUMER_KEY, now=NOW)

    assert not result.ok
    assert result.reason == "signature_mismatch"


def test_missing_signature_is_a_named_failure_not_an_exception():
    body = json.dumps(api_key_payload()).encode()

    assert verify_webhook(body, None, CONSUMER_KEY, now=NOW).reason == "signature_mismatch"


def test_stale_delivery_is_replayed_out():
    body, signature = signed(api_key_payload())

    result = verify_webhook(
        body, signature, CONSUMER_KEY, now=datetime(2026, 12, 9, tzinfo=UTC)
    )

    assert not result.ok
    assert result.reason == "outside_replay_window"


def test_unknown_schema_version_is_rejected_instead_of_guessed():
    body, signature = signed(api_key_payload(schemaVersion="v2"))

    result = verify_webhook(body, signature, CONSUMER_KEY, now=NOW)

    assert not result.ok
    assert result.reason == "unsupported_schema"


def test_oauth_v1_is_normalised_to_the_same_internal_shape():
    payload = {
        "schemaVersion": "oauth_v1",
        "webhookId": "wh-2",
        "oauthClientId": "oauth-client",
        "userId": "user-2",
        "eventType": "CONNECTION_ADDED",
        "accountId": None,
        "connectionId": "auth-2",
        "eventTimestamp": "2026-12-08T12:00:00Z",
    }
    body, signature = signed(payload)

    result = verify_webhook(body, signature, CONSUMER_KEY, now=NOW)

    assert result.ok
    assert result.schema == "oauth_v1"
    assert result.payload["_normalised"]["client_id"] == "oauth-client"
    assert result.payload["_normalised"]["authorization_id"] == "auth-2"


def test_expected_client_id_is_enforced_when_configured():
    body, signature = signed(api_key_payload())

    result = verify_webhook(
        body, signature, CONSUMER_KEY, now=NOW, expected_client_id="someone-else"
    )

    assert not result.ok
    assert result.reason == "client_mismatch"
    assert verify_webhook(
        body, signature, CONSUMER_KEY, now=NOW, expected_client_id="client-1"
    ).ok


def test_deprecated_webhook_secret_cannot_be_used_as_the_hmac_key():
    payload = api_key_payload(webhookSecret="payload-secret")
    body, signature = signed(payload, key="payload-secret")

    result = verify_webhook(body, signature, CONSUMER_KEY, now=NOW)

    assert not result.ok
    assert result.reason == "signature_mismatch"


def test_invalid_json_is_a_named_failure():
    result = verify_webhook(b"{not json", "signature", CONSUMER_KEY, now=NOW)

    assert not result.ok
    assert result.reason == "invalid_json"


def test_event_timestamp_parsing_is_utc_and_strict():
    assert parse_event_timestamp("2026-12-08T12:00:00Z") == NOW.replace(minute=0)
    assert parse_event_timestamp("2026-12-08T07:00:00-05:00") == NOW.replace(minute=0)


def test_normalise_payload_keys_are_the_contract():
    _, normalised = normalise_payload(api_key_payload())

    assert set(normalised) == {
        "webhook_id",
        "client_id",
        "user_id",
        "event_type",
        "account_id",
        "authorization_id",
    }
