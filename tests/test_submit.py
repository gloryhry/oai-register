from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch
from urllib import error

from openai_register.config import Retools2APIConfig
from openai_register.submit import Retools2APISubmitError, submit_access_token_to_retools2api


class _FakeResponse:
    def __init__(self, status: int, body: dict):
        self.status = status
        self._body = json.dumps(body).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_submit_access_token_to_retools2api_success() -> None:
    config = Retools2APIConfig(
        enabled=True,
        base_url="https://example.com",
        auth_key="secret",
        timeout_seconds=15,
        verify_tls=True,
    )

    with patch("openai_register.submit.request.urlopen", return_value=_FakeResponse(200, {"added": 1})) as mocked:
        result = submit_access_token_to_retools2api(config, "token-123")

    assert result is not None
    assert result.request_url == "https://example.com/api/accounts"
    assert result.status_code == 200
    assert result.response == {"added": 1}
    req = mocked.call_args.args[0]
    assert req.full_url == "https://example.com/api/accounts"
    assert req.get_header("Authorization") == "Bearer secret"
    assert json.loads(req.data.decode("utf-8")) == {"tokens": ["token-123"]}


def test_submit_access_token_to_retools2api_requires_access_token() -> None:
    config = Retools2APIConfig(enabled=True)

    try:
        submit_access_token_to_retools2api(config, "")
    except Retools2APISubmitError as exc:
        assert "access_token 为空" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected Retools2APISubmitError")


def test_submit_access_token_to_retools2api_falls_back_to_local_store(tmp_path: Path) -> None:
    config = Retools2APIConfig(
        enabled=True,
        base_url="https://example.com",
        timeout_seconds=15,
        verify_tls=True,
    )
    chatgpt2api_root = tmp_path / "chatgpt2api"
    (chatgpt2api_root / "services").mkdir(parents=True)
    (chatgpt2api_root / "services" / "account_service.py").write_text("# marker\n", encoding="utf-8")

    with patch("openai_register.submit.request.urlopen", side_effect=error.URLError("dns fail")):
        with patch("openai_register.submit._find_local_chatgpt2api_root", return_value=chatgpt2api_root):
            result = submit_access_token_to_retools2api(config, "token-abc")

    assert result is not None
    assert result.status_code == 200
    assert result.response["mode"] == "local_store_fallback"
    assert result.response["added"] == 1

    store_file = chatgpt2api_root / "data" / "accounts.json"
    saved = json.loads(store_file.read_text(encoding="utf-8"))
    assert saved[0]["access_token"] == "token-abc"
    assert saved[0]["type"] == "Free"
