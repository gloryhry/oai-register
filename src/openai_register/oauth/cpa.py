from __future__ import annotations

from dataclasses import dataclass

from ..browser import BrowserSession

DEFAULT_START_URL = "https://chatgpt.com"


@dataclass(frozen=True)
class StartUrlResult:
    url: str
    source_url: str


class DirectStartUrlOpener:
    def __init__(self, browser: BrowserSession) -> None:
        self.browser = browser

    def open(self, url: str = DEFAULT_START_URL, *, timeout_seconds: float = 45.0) -> StartUrlResult:
        page = self.browser.open(url, timeout=timeout_seconds)
        current_url = self.browser.current_url(page) or url
        self.browser.log(f"已直接打开起始页面: {current_url}")
        return StartUrlResult(url=url, source_url=current_url)
