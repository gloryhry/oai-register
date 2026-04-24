from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .browser import BrowserSession

SESSION_URL = "https://chat.openai.com/api/auth/session"


class TokenExtractionError(RuntimeError):
    """无法提取 accessToken。"""


@dataclass(frozen=True)
class TokenExtractionResult:
    access_token: str
    session_payload: dict[str, Any]
    session_url: str = SESSION_URL


def extract_session_token(browser: BrowserSession) -> TokenExtractionResult:
    browser.log("步骤 6：正在打开 /api/auth/session 提取 accessToken。")
    tab = browser.new_tab(new_context=False)
    tab.get(SESSION_URL, timeout=30)
    try:
        tab.wait.doc_loaded(timeout=30)
    except Exception:
        pass

    payload = _read_session_payload(tab)
    access_token = str(payload.get("accessToken") or "").strip()
    if not access_token:
        browser.snapshot("session-missing-access-token", tab=tab)
        raise TokenExtractionError("/api/auth/session 响应中不存在 accessToken。")
    browser.log("步骤 6：已成功提取 accessToken。")
    return TokenExtractionResult(access_token=access_token, session_payload=trim_session_payload(payload))


def parse_session_payload(raw: str | bytes | dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw, dict):
        payload = raw
    else:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        text = text.strip()
        if not text:
            raise TokenExtractionError("session 响应为空。")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise TokenExtractionError(f"session 响应不是合法 JSON: {text[:120]}") from exc
    if not isinstance(payload, dict):
        raise TokenExtractionError("session 响应根节点不是对象。")
    return payload


def trim_session_payload(payload: dict[str, Any]) -> dict[str, Any]:
    user = payload.get("user") if isinstance(payload.get("user"), dict) else {}
    return {
        "user": {
            "id": user.get("id"),
            "name": user.get("name"),
            "email": user.get("email"),
            "image": user.get("image"),
        },
        "expires": payload.get("expires"),
        "authProvider": payload.get("authProvider"),
        "accessTokenPresent": bool(payload.get("accessToken")),
    }


def write_result_json(path: str | Path, payload: dict[str, Any]) -> Path:
    result_path = Path(path)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return result_path


def _read_session_payload(tab: Any) -> dict[str, Any]:
    try:
        payload = tab.json
        if isinstance(payload, dict):
            return payload
    except Exception:
        pass

    for candidate in (
        getattr(tab, "html", ""),
        tab.run_js("return document.body?.innerText || document.body?.textContent || '';"),
        tab.run_js(
            """
            return (() => {
              try {
                const xhr = new XMLHttpRequest();
                xhr.open('GET', location.href, false);
                xhr.send(null);
                return xhr.responseText || '';
              } catch (error) {
                return '';
              }
            })();
            """
        ),
    ):
        try:
            return parse_session_payload(candidate)
        except TokenExtractionError:
            continue
    raise TokenExtractionError("无法读取 /api/auth/session 的 JSON 响应。")
