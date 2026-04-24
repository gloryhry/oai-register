from __future__ import annotations

from openai_register.browser import _env_flag_enabled, _resolve_chrome_path
from openai_register.config import BrowserConfig


def test_resolve_chrome_path_prefers_env_override(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_REGISTER_CHROME_PATH", "/usr/bin/chromium")

    path = _resolve_chrome_path(BrowserConfig(chrome_path="/bin/google-chrome"))

    assert path == "/usr/bin/chromium"


def test_env_flag_enabled_accepts_truthy_values(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_REGISTER_CHROMIUM_NO_SANDBOX", "true")

    assert _env_flag_enabled("OPENAI_REGISTER_CHROMIUM_NO_SANDBOX") is True


def test_env_flag_enabled_rejects_empty_values(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_REGISTER_CHROMIUM_NO_SANDBOX", raising=False)

    assert _env_flag_enabled("OPENAI_REGISTER_CHROMIUM_NO_SANDBOX") is False
