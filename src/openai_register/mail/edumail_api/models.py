from __future__ import annotations

from copy import deepcopy
import json
from dataclasses import dataclass, field, replace
from typing import Any

JsonDict = dict[str, Any]


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    body: bytes
    url: str

    @property
    def text(self) -> str:
        content_type = self.headers.get("Content-Type", "")
        charset = "utf-8"
        for part in content_type.split(";"):
            part = part.strip()
            if part.lower().startswith("charset="):
                charset = part.split("=", 1)[1].strip()
                break
        return self.body.decode(charset, errors="replace")

    def json(self) -> Any:
        return json.loads(self.text)


@dataclass(frozen=True)
class Timestamp:
    date: str
    timezone_type: int | None = None
    timezone: str | None = None

    @classmethod
    def from_dict(cls, data: JsonDict | None) -> "Timestamp | None":
        if not data:
            return None
        return cls(
            date=str(data.get("date", "")),
            timezone_type=data.get("timezone_type"),
            timezone=data.get("timezone"),
        )


@dataclass(frozen=True)
class MailMessage:
    id: int
    subject: str
    sender_email: str
    sender_name: str | None = None
    timestamp: Timestamp | None = None
    date: str | None = None
    datediff: str | None = None
    content: str | None = None

    @classmethod
    def from_dict(cls, data: JsonDict) -> "MailMessage":
        return cls(
            id=int(data["id"]),
            subject=str(data.get("subject", "")),
            sender_email=str(data.get("sender_email", "")),
            sender_name=data.get("sender_name"),
            timestamp=Timestamp.from_dict(data.get("timestamp")),
            date=data.get("date"),
            datediff=data.get("datediff"),
            content=data.get("content"),
        )


@dataclass(frozen=True)
class MailboxState:
    email: str
    messages: tuple[MailMessage, ...] = ()
    deleted: tuple[int, ...] = ()
    error: str = ""
    initial: bool = False
    overflow: bool = False

    @classmethod
    def from_dict(cls, data: JsonDict | None) -> "MailboxState | None":
        if not data or "email" not in data:
            return None
        messages = tuple(MailMessage.from_dict(item) for item in data.get("messages", []))
        deleted = tuple(int(item) for item in data.get("deleted", []))
        return cls(
            email=str(data.get("email", "")),
            messages=messages,
            deleted=deleted,
            error=str(data.get("error", "")),
            initial=bool(data.get("initial", False)),
            overflow=bool(data.get("overflow", False)),
        )


@dataclass(frozen=True)
class LivewireComponentSnapshot:
    component_id: str
    fingerprint: JsonDict
    server_memo: JsonDict
    effects: JsonDict = field(default_factory=dict)
    raw: JsonDict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return str(self.fingerprint.get("name", ""))

    def build_payload(self, updates: list[JsonDict]) -> JsonDict:
        return {
            "fingerprint": self.fingerprint,
            "serverMemo": self.server_memo,
            "updates": updates,
        }

    def apply_response(self, response: "LivewireResponse") -> "LivewireComponentSnapshot":
        server_memo = _merge_server_memo(self.server_memo, response.server_memo)
        return replace(self, server_memo=server_memo, effects=response.effects)

    @property
    def mailbox_state(self) -> MailboxState | None:
        return MailboxState.from_dict(self.server_memo.get("data"))


@dataclass(frozen=True)
class LivewireResponse:
    effects: JsonDict
    server_memo: JsonDict
    raw: JsonDict

    @classmethod
    def from_dict(cls, data: JsonDict) -> "LivewireResponse":
        return cls(
            effects=dict(data.get("effects", {})),
            server_memo=dict(data.get("serverMemo", {})),
            raw=data,
        )

    @property
    def redirect(self) -> str | None:
        value = self.effects.get("redirect")
        return str(value) if value else None

    @property
    def mailbox_state(self) -> MailboxState | None:
        return MailboxState.from_dict(self.server_memo.get("data"))


@dataclass(frozen=True)
class MailboxPage:
    html: str
    components: dict[str, LivewireComponentSnapshot]

    def component(self, name: str) -> LivewireComponentSnapshot:
        return self.components[name]


@dataclass(frozen=True)
class EmailOperationResult:
    email: str
    domain: str | None
    emails: tuple[str, ...]
    response: LivewireResponse


def _merge_server_memo(base: JsonDict, update: JsonDict) -> JsonDict:
    if not update:
        return deepcopy(base)

    merged = deepcopy(base)
    for key, value in update.items():
        if key == "data" and isinstance(merged.get("data"), dict) and isinstance(value, dict):
            merged["data"] = {**merged["data"], **value}
            continue
        merged[key] = value
    return merged
