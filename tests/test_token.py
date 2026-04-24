from __future__ import annotations

import pytest

from openai_register.token import TokenExtractionError, parse_session_payload, trim_session_payload


def test_parse_session_payload_accepts_json_text() -> None:
    payload = parse_session_payload('{"accessToken":"token-123","user":{"email":"demo@example.com"},"expires":"tomorrow"}')
    assert payload["accessToken"] == "token-123"
    assert payload["user"]["email"] == "demo@example.com"


def test_parse_session_payload_rejects_invalid_json() -> None:
    with pytest.raises(TokenExtractionError):
        parse_session_payload("not-json")


def test_trim_session_payload_strips_sensitive_fields() -> None:
    trimmed = trim_session_payload(
        {
            "accessToken": "token-123",
            "refreshToken": "refresh-xyz",
            "authProvider": "auth0",
            "expires": "tomorrow",
            "user": {"id": "u_1", "name": "Demo", "email": "demo@example.com", "image": "https://img"},
        }
    )
    assert trimmed == {
        "user": {"id": "u_1", "name": "Demo", "email": "demo@example.com", "image": "https://img"},
        "expires": "tomorrow",
        "authProvider": "auth0",
        "accessTokenPresent": True,
    }
