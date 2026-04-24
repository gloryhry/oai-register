from __future__ import annotations

from openai_register.browser import (
    _env_flag_enabled,
    _resolve_chrome_path,
    _resolve_proxy_bypass_list,
    _resolve_proxy_server,
)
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


def test_resolve_proxy_server_prefers_explicit_chromium_proxy(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_REGISTER_CHROMIUM_PROXY_SERVER", "http://proxy-gost:18080")
    monkeypatch.setenv("ALL_PROXY", "http://fallback-proxy:8080")

    assert _resolve_proxy_server() == "http://proxy-gost:18080"


def test_resolve_proxy_server_falls_back_to_standard_proxy_env(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_REGISTER_CHROMIUM_PROXY_SERVER", raising=False)
    monkeypatch.setenv("ALL_PROXY", "http://proxy-gost:18080")

    assert _resolve_proxy_server() == "http://proxy-gost:18080"


def test_resolve_proxy_bypass_list_normalizes_no_proxy(monkeypatch) -> None:
    monkeypatch.setenv("NO_PROXY", "localhost, 127.0.0.1,proxy-gost")

    assert _resolve_proxy_bypass_list() == "localhost;127.0.0.1;proxy-gost"
