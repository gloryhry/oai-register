from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .config import BrowserConfig


class BrowserAutomationError(RuntimeError):
    """浏览器自动化错误。"""


@dataclass
class DiagnosticArtifact:
    label: str
    url: str
    html_path: Path | None = None
    screenshot_path: Path | None = None
    metadata_path: Path | None = None


@dataclass
class BrowserSession:
    page: Any
    artifacts_dir: Path
    recent_logs: list[str] = field(default_factory=list)

    @classmethod
    def launch(cls, config: BrowserConfig, artifacts_dir: Path) -> "BrowserSession":
        from DrissionPage import ChromiumOptions, ChromiumPage

        artifacts_dir.mkdir(parents=True, exist_ok=True)
        options = ChromiumOptions()
        options.set_browser_path(_resolve_chrome_path(config))
        options.auto_port(True)
        options.incognito(config.incognito)
        options.headless(config.headless)
        proxy_server = _resolve_proxy_server()
        if proxy_server:
            options.set_argument(f"--proxy-server={proxy_server}")
        proxy_bypass_list = _resolve_proxy_bypass_list()
        if proxy_bypass_list:
            options.set_argument(f"--proxy-bypass-list={proxy_bypass_list}")
        if _env_flag_enabled("OPENAI_REGISTER_CHROMIUM_NO_SANDBOX"):
            options.set_argument("--no-sandbox")
        if _env_flag_enabled("OPENAI_REGISTER_CHROMIUM_DISABLE_DEV_SHM"):
            options.set_argument("--disable-dev-shm-usage")
        page = ChromiumPage(options)
        return cls(page=page, artifacts_dir=artifacts_dir)

    def close(self) -> None:
        try:
            self.page.quit(force=True)
        except Exception:
            pass

    def log(self, message: str) -> None:
        entry = f"[{datetime.now(timezone.utc).isoformat()}] {message}"
        self.recent_logs.append(entry)
        self.recent_logs[:] = self.recent_logs[-200:]
        print(entry, flush=True)

    def open(self, url: str, *, timeout: float = 30.0) -> Any:
        self.log(f"打开页面: {url}")
        self.page.get(url, timeout=timeout)
        try:
            self.page.wait.doc_loaded(timeout=timeout)
        except Exception:
            pass
        return self.page

    def new_tab(self, url: str | None = None, *, new_context: bool = False) -> Any:
        tab = self.page.new_tab(url=url, new_context=new_context)
        if url:
            self.log(f"新标签页打开: {url}")
            try:
                tab.wait.doc_loaded(timeout=30)
            except Exception:
                pass
        return tab

    def wait_until(
        self,
        predicate: Callable[[], Any],
        *,
        timeout_seconds: float,
        interval_seconds: float = 0.25,
        description: str,
    ) -> Any:
        deadline = time.monotonic() + timeout_seconds
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                result = predicate()
                if result:
                    return result
            except Exception as exc:  # pragma: no cover
                last_error = exc
            time.sleep(interval_seconds)
        if last_error:
            raise BrowserAutomationError(f"{description} 超时，最后错误: {last_error}") from last_error
        raise BrowserAutomationError(f"{description} 超时。")

    def current_url(self, tab: Any | None = None) -> str:
        target = tab or self.page
        try:
            return str(target.url or "")
        except Exception:
            pass
        try:
            return str(target.run_js("return location.href;"))
        except Exception:
            return ""

    def html(self, tab: Any | None = None) -> str:
        target = tab or self.page
        try:
            return str(target.html or "")
        except Exception:
            pass
        try:
            return str(target.run_js("return document.documentElement.outerHTML;"))
        except Exception:
            return ""

    def text(self, tab: Any | None = None) -> str:
        target = tab or self.page
        try:
            return str(
                target.run_js(
                    "return (document.body?.innerText || document.body?.textContent || '').replace(/\\s+/g, ' ').trim();"
                )
                or ""
            )
        except Exception:
            return ""

    def snapshot(self, label: str, *, tab: Any | None = None) -> DiagnosticArtifact:
        target = tab or self.page
        safe_label = _slug(label)
        html_path = self.artifacts_dir / f"{safe_label}.html"
        screenshot_path = self.artifacts_dir / f"{safe_label}.png"
        metadata_path = self.artifacts_dir / f"{safe_label}.json"
        url = self.current_url(target)

        html_path.write_text(self.html(target), encoding="utf-8")
        try:
            target.get_screenshot(path=str(screenshot_path.parent), name=screenshot_path.name, full_page=True)
        except Exception:
            screenshot_path = None

        metadata_path.write_text(
            json.dumps(
                {
                    "label": label,
                    "url": url,
                    "captured_at": datetime.now(timezone.utc).isoformat(),
                    "recent_logs": self.recent_logs[-50:],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        artifact = DiagnosticArtifact(
            label=label,
            url=url,
            html_path=html_path,
            screenshot_path=screenshot_path,
            metadata_path=metadata_path,
        )
        self.log(f"写入诊断快照: {label}")
        return artifact


def _slug(value: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip("-")
    return text or "snapshot"


def _resolve_chrome_path(config: BrowserConfig) -> str:
    override = os.getenv("OPENAI_REGISTER_CHROME_PATH", "").strip()
    return override or config.chrome_path


def _resolve_proxy_server() -> str | None:
    for name in (
        "OPENAI_REGISTER_CHROMIUM_PROXY_SERVER",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "ALL_PROXY",
        "https_proxy",
        "http_proxy",
        "all_proxy",
    ):
        value = os.getenv(name, "").strip()
        if value:
            return value
    return None


def _resolve_proxy_bypass_list() -> str | None:
    for name in ("OPENAI_REGISTER_CHROMIUM_PROXY_BYPASS_LIST", "NO_PROXY", "no_proxy"):
        raw_value = os.getenv(name, "").strip()
        if raw_value:
            items = [item.strip() for item in raw_value.split(",") if item.strip()]
            if items:
                return ";".join(items)
    return None


def _env_flag_enabled(name: str) -> bool:
    value = os.getenv(name, "").strip().lower()
    return value in {"1", "true", "yes", "on"}
