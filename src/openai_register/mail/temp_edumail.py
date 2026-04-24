from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Callable, Iterable

try:
    from edumail_api import EdumailClient, MailMessage
except ModuleNotFoundError:  # pragma: no cover - 本地 sibling 仓库兜底
    sibling_root = Path(__file__).resolve().parents[4] / "temp-edumail-su"
    if sibling_root.exists():
        sys.path.insert(0, str(sibling_root))
    from edumail_api import EdumailClient, MailMessage

from ..config import TempEdumailConfig

OPENAI_SENDER = "noreply@tm.openai.com"
CODE_PATTERN = re.compile(r"\b(\d{6})\b")
EXPLICIT_CODE_PATTERNS = (
    re.compile(r"(?:chatgpt|openai)[^0-9]{0,40}code(?:\s+is|：|:)?\s*(\d{6})", re.IGNORECASE),
    re.compile(r"your\s+(?:chatgpt\s+)?code(?:\s+is|：|:)?\s*(\d{6})", re.IGNORECASE),
    re.compile(r"verification\s+code(?:\s+is|：|:)?\s*(\d{6})", re.IGNORECASE),
    re.compile(r"验证码(?:为|是|：|:)?\s*(\d{6})", re.IGNORECASE),
)


@dataclass(frozen=True)
class VerificationCodeMatch:
    code: str
    message_id: int
    sender_email: str
    subject: str


@dataclass(frozen=True)
class MailboxHandle:
    email: str
    domain: str | None


class TempEdumailService:
    def __init__(
        self,
        config: TempEdumailConfig,
        *,
        client: EdumailClient | None = None,
        logger: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.client = client or EdumailClient()
        self.logger = logger

    def create_mailbox(self, *, username: str | None = None) -> MailboxHandle:
        self._log("步骤 0：正在初始化 temp-edumail 会话。")
        self.client.bootstrap()
        if username:
            self._log(f"步骤 0：使用指定用户名创建临时邮箱，domain={self.config.domain or '随机'}。")
            result = self.client.create_email(username, domain=self.config.domain)
        else:
            self._log(f"步骤 0：正在创建随机临时邮箱，domain={self.config.domain or '随机'}。")
            result = self.client.create_random_email(domain=self.config.domain)
        self._log(f"步骤 0：临时邮箱创建成功：{result.email}")
        return MailboxHandle(email=result.email, domain=result.domain)

    def poll_openai_verification_code(
        self,
        email: str,
        *,
        seen_message_ids: set[int] | None = None,
        on_first_timeout: Callable[[], None] | None = None,
    ) -> VerificationCodeMatch:
        seen_ids = seen_message_ids if seen_message_ids is not None else set()
        deadline = time.monotonic() + self.config.poll_timeout_seconds
        resend_used = False
        attempt = 0

        while True:
            attempt += 1
            self._log(f"步骤 4：第 {attempt} 次轮询验证码邮件。")
            state = self.client.fetch_messages(email=email)
            self._log(f"步骤 4：当前收件箱邮件数={len(state.messages)}。")
            match = extract_openai_verification_code(state.messages, seen_message_ids=seen_ids)
            if match:
                seen_ids.add(match.message_id)
                self._log(
                    f"步骤 4：已获取验证码 {match.code}，message_id={match.message_id}，sender={match.sender_email}。"
                )
                return match

            if time.monotonic() >= deadline:
                if on_first_timeout and not resend_used:
                    resend_used = True
                    self._log("步骤 4：首次轮询超时，准备触发页面 resend 并继续轮询。")
                    on_first_timeout()
                    deadline = time.monotonic() + self.config.poll_timeout_seconds
                else:
                    raise TimeoutError("temp-edumail 在超时时间内未收到可用的 OpenAI 验证码邮件。")

            time.sleep(self.config.poll_interval_seconds)

    def _log(self, message: str) -> None:
        if self.logger:
            self.logger(message)


def extract_openai_verification_code(
    messages: Iterable[MailMessage],
    *,
    seen_message_ids: set[int] | None = None,
) -> VerificationCodeMatch | None:
    seen_ids = seen_message_ids or set()
    unique_messages = [message for message in messages if int(message.id) not in seen_ids]
    preferred = [message for message in unique_messages if (message.sender_email or "").strip().lower() == OPENAI_SENDER]
    ordered = preferred + [message for message in unique_messages if message not in preferred]

    for message in ordered:
        for haystack in (message.subject or "", message.content or ""):
            code = _extract_code_from_text(haystack)
            if code:
                return VerificationCodeMatch(
                    code=code,
                    message_id=int(message.id),
                    sender_email=message.sender_email,
                    subject=message.subject,
                )
    return None


def _extract_code_from_text(text: str) -> str | None:
    normalized = re.sub(r"<[^>]+>", " ", text or "")
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if not normalized:
        return None

    for pattern in EXPLICIT_CODE_PATTERNS:
        match = pattern.search(normalized)
        if match:
            return match.group(1)

    for match in CODE_PATTERN.finditer(normalized):
        start, end = match.span(1)
        window = normalized[max(0, start - 40): min(len(normalized), end + 40)]
        if re.search(r"code|验证码|chatgpt|openai|verification", window, re.IGNORECASE):
            return match.group(1)

    return None
