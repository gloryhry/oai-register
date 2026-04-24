from __future__ import annotations

from openai_register.cli import _build_retools2api_submit_payload
from openai_register.config import Retools2APIConfig
from openai_register.submit import Retools2APISubmitResult


def test_build_retools2api_submit_payload_returns_failed_payload() -> None:
    config = Retools2APIConfig(enabled=True, base_url="https://example.com")

    payload = _build_retools2api_submit_payload(config, None, "network error")

    assert payload == {
        "status": "failed",
        "request_url": "https://example.com/api/accounts",
        "error": "network error",
    }


def test_build_retools2api_submit_payload_returns_success_payload() -> None:
    config = Retools2APIConfig(enabled=True, base_url="https://example.com")
    result = Retools2APISubmitResult(
        request_url="https://example.com/api/accounts",
        status_code=200,
        response={"added": 1},
    )

    payload = _build_retools2api_submit_payload(config, result, "")

    assert payload == {
        "status": "success",
        "request_url": "https://example.com/api/accounts",
        "status_code": 200,
        "response": {"added": 1},
    }
