"""BE-12: a malformed credential must not be echoed into startup logs."""


def test_invalid_service_role_key_error_omits_value_fragment():
    from config import Settings

    bad_key = "SECRET_PREFIX_SHOULD_NOT_APPEAR"
    try:
        Settings(
            SUPABASE_URL="http://test.db.local",
            SUPABASE_SERVICE_ROLE_KEY=bad_key,
        )
    except ValueError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected Settings to reject the malformed key")

    assert "SUPABASE_SERVICE_ROLE_KEY" in message
    assert "eyJ" in message and "sb_secret_" in message
    assert bad_key not in message
    assert bad_key[:10] not in message
