from __future__ import annotations

from openai_register.oauth import DEFAULT_START_URL, DirectStartUrlOpener


class FakeBrowser:
    def __init__(self) -> None:
        self.open_calls: list[tuple[str, float]] = []
        self.logs: list[str] = []

    def open(self, url: str, *, timeout: float):
        self.open_calls.append((url, timeout))
        return object()

    def current_url(self, _page) -> str:
        return DEFAULT_START_URL

    def log(self, message: str) -> None:
        self.logs.append(message)


def test_direct_start_url_opener_opens_chatgpt_home() -> None:
    browser = FakeBrowser()

    result = DirectStartUrlOpener(browser).open()

    assert browser.open_calls == [(DEFAULT_START_URL, 45.0)]
    assert result.url == DEFAULT_START_URL
    assert result.source_url == DEFAULT_START_URL
    assert any("已直接打开起始页面" in item for item in browser.logs)
