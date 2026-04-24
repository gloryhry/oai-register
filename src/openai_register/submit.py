from __future__ import annotations

import json
import ssl
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib import error, request

from .config import Retools2APIConfig


class Retools2APISubmitError(RuntimeError):
    """提交 access token 到 Retools2API 失败。"""


@dataclass(frozen=True)
class Retools2APISubmitResult:
    request_url: str
    status_code: int
    response: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_url": self.request_url,
            "status_code": self.status_code,
            "response": self.response,
        }


def submit_access_token_to_retools2api(
    config: Retools2APIConfig,
    access_token: str,
    *,
    logger: Callable[[str], None] | None = None,
) -> Retools2APISubmitResult | None:
    if not config.enabled:
        _log(logger, "Retools2API 提交已禁用，跳过。")
        return None

    token = str(access_token or "").strip()
    if not token:
        raise Retools2APISubmitError("access_token 为空，无法提交到 Retools2API。")

    endpoint = f"{config.base_url.rstrip('/')}/api/accounts"
    payload = json.dumps({"tokens": [token]}, ensure_ascii=False).encode("utf-8")
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    auth_key = str(config.auth_key or "").strip()
    if auth_key:
        headers["Authorization"] = f"Bearer {auth_key}"

    _log(logger, f"步骤 7：正在提交 access token 到 Retools2API：{endpoint}")
    req = request.Request(endpoint, data=payload, headers=headers, method="POST")
    ssl_context = ssl.create_default_context() if config.verify_tls else ssl._create_unverified_context()

    try:
        with request.urlopen(req, timeout=config.timeout_seconds, context=ssl_context) as resp:
            raw_body = resp.read().decode("utf-8", errors="replace")
            body = _parse_json_body(raw_body)
            result = Retools2APISubmitResult(
                request_url=endpoint,
                status_code=int(getattr(resp, "status", 200)),
                response=body,
            )
            _log(logger, f"步骤 7：Retools2API 提交成功，status={result.status_code}。")
            return result
    except error.HTTPError as exc:
        raw_body = exc.read().decode("utf-8", errors="replace")
        body = _parse_json_body(raw_body)
        raise Retools2APISubmitError(_build_submit_error_message(exc.code, body)) from exc
    except error.URLError as exc:
        fallback = _submit_access_token_to_local_chatgpt2api_store(token, endpoint, logger=logger)
        if fallback is not None:
            _log(logger, "步骤 7：远程提交失败，已回退为写入本地 chatgpt2api 账户仓库。")
            return fallback
        raise Retools2APISubmitError(f"Retools2API 请求失败: {exc.reason}") from exc


def _parse_json_body(raw_body: str) -> dict[str, Any]:
    text = str(raw_body or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text}
    return data if isinstance(data, dict) else {"data": data}


def _build_submit_error_message(status_code: int, body: dict[str, Any]) -> str:
    detail = body.get("detail")
    if isinstance(detail, dict):
        detail_message = str(detail.get("error") or "").strip()
        if detail_message:
            return f"Retools2API 提交失败: HTTP {status_code} - {detail_message}"
    error_message = str(body.get("error") or "").strip()
    if error_message:
        return f"Retools2API 提交失败: HTTP {status_code} - {error_message}"
    raw_message = str(body.get("raw") or "").strip()
    if raw_message:
        return f"Retools2API 提交失败: HTTP {status_code} - {raw_message}"
    return f"Retools2API 提交失败: HTTP {status_code}"


def _log(logger: Callable[[str], None] | None, message: str) -> None:
    if logger:
        logger(message)


def _submit_access_token_to_local_chatgpt2api_store(
    access_token: str,
    endpoint: str,
    *,
    logger: Callable[[str], None] | None = None,
) -> Retools2APISubmitResult | None:
    root = _find_local_chatgpt2api_root()
    if root is None:
        return None

    store_file = root / "data" / "accounts.json"
    items = _load_local_accounts(store_file)
    indexed = {
        str(item.get("access_token") or "").strip(): dict(item)
        for item in items
        if isinstance(item, dict) and str(item.get("access_token") or "").strip()
    }

    current = indexed.get(access_token)
    added = 1 if current is None else 0
    skipped = 0 if current is None else 1
    indexed[access_token] = _normalize_local_account(current or {}, access_token)

    next_items = list(indexed.values())
    store_file.parent.mkdir(parents=True, exist_ok=True)
    store_file.write_text(json.dumps(next_items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _log(logger, f"步骤 7：本地回退写入成功: {store_file}")
    return Retools2APISubmitResult(
        request_url=endpoint,
        status_code=200,
        response={
            "mode": "local_store_fallback",
            "added": added,
            "skipped": skipped,
            "items": [
                {
                    "access_token": item.get("access_token"),
                    "type": item.get("type"),
                    "status": item.get("status"),
                    "quota": item.get("quota"),
                    "email": item.get("email"),
                    "user_id": item.get("user_id"),
                }
                for item in next_items
            ],
            "store_file": str(store_file),
        },
    )


def _find_local_chatgpt2api_root() -> Path | None:
    candidates = [
        Path(__file__).resolve().parents[3] / "chatgpt2api",
        Path.cwd() / "chatgpt2api",
    ]
    for candidate in candidates:
        if (candidate / "services" / "account_service.py").exists():
            return candidate
    return None


def _load_local_accounts(store_file: Path) -> list[dict[str, Any]]:
    if not store_file.exists():
        return []
    try:
        data = json.loads(store_file.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _normalize_local_account(current: dict[str, Any], access_token: str) -> dict[str, Any]:
    return {
        **current,
        "access_token": access_token,
        "type": str(current.get("type") or "Free"),
        "status": str(current.get("status") or "正常"),
        "quota": int(current.get("quota") or 0),
        "image_quota_unknown": bool(current.get("image_quota_unknown")),
        "email": current.get("email"),
        "user_id": current.get("user_id"),
        "limits_progress": current.get("limits_progress") if isinstance(current.get("limits_progress"), list) else [],
        "default_model_slug": current.get("default_model_slug"),
        "restore_at": current.get("restore_at"),
        "success": int(current.get("success") or 0),
        "fail": int(current.get("fail") or 0),
        "last_used_at": current.get("last_used_at"),
    }
