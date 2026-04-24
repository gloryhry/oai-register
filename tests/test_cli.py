from __future__ import annotations

from pathlib import Path

from openai_register.cli import _build_batch_payload, _build_retools2api_submit_payload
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


def test_build_batch_payload_returns_partial_failed_summary() -> None:
    payload = _build_batch_payload(
        results=[
            {"status": "success", "email": "ok@example.com"},
            {"status": "failed", "email": "bad@example.com"},
        ],
        artifacts_dir=Path("/tmp/artifacts"),
        created_at="2026-04-24T00:00:00+00:00",
    )

    assert payload == {
        "status": "partial_failed",
        "created_at": "2026-04-24T00:00:00+00:00",
        "artifacts_dir": "/tmp/artifacts",
        "total_runs": 2,
        "success_runs": 1,
        "failed_runs": 1,
        "results": [
            {"status": "success", "email": "ok@example.com"},
            {"status": "failed", "email": "bad@example.com"},
        ],
    }
