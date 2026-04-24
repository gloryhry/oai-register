from __future__ import annotations

import html
import json
from dataclasses import dataclass
from typing import Any

from openai_register.mail.edumail_api import EdumailClient, HttpResponse


@dataclass
class QueuedResponse:
    method: str
    url: str
    response: HttpResponse


class FakeTransport:
    def __init__(self, responses: list[QueuedResponse], cookies: dict[str, str] | None = None) -> None:
        self.responses = list(responses)
        self.cookies = dict(cookies or {})
        self.requests: list[dict[str, Any]] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_data: dict[str, Any] | None = None,
        data: bytes | None = None,
    ) -> HttpResponse:
        self.requests.append(
            {
                "method": method,
                "url": url,
                "headers": headers or {},
                "json_data": json_data,
                "data": data,
            }
        )
        if not self.responses:
            raise AssertionError(f"未预置响应: {method} {url}")
        queued = self.responses.pop(0)
        if queued.method != method or queued.url != url:
            raise AssertionError(f"请求顺序不匹配: expected {queued.method} {queued.url}, got {method} {url}")
        return queued.response

    def get_cookie(self, name: str) -> str | None:
        return self.cookies.get(name)


def test_bootstrap_parses_components() -> None:
    transport = FakeTransport(
        [QueuedResponse("GET", "https://edumail.su/mailbox", html_response(mailbox_html()))],
        cookies={"XSRF-TOKEN": "token-value"},
    )
    client = EdumailClient(transport=transport)

    page = client.bootstrap()

    assert "frontend.actions" in page.components
    assert "frontend.app" in page.components
    assert client.available_domains[0] == "edumail.edu.rs"
    assert client.current_email == "seed@edumail.edu.rs"


def test_current_email_falls_back_when_frontend_app_missing() -> None:
    transport = FakeTransport(
        [QueuedResponse("GET", "https://edumail.su/mailbox", html_response(root_html()))],
        cookies={"XSRF-TOKEN": "cookie-token"},
    )
    client = EdumailClient(transport=transport)

    client.bootstrap()

    assert client.current_email is None


def test_set_domain_posts_livewire_payload() -> None:
    transport = FakeTransport(
        [
            QueuedResponse("GET", "https://edumail.su/mailbox", html_response(mailbox_html())),
            QueuedResponse(
                "POST",
                "https://edumail.su/livewire/message/frontend.actions",
                json_response(
                    {
                        "effects": {"html": None},
                        "serverMemo": {
                            "data": {
                                "in_app": False,
                                "user": None,
                                "domain": "neo.oxfor.edu.pl",
                                "domains": ["edumail.edu.rs", "neo.oxfor.edu.pl"],
                                "email": "seed@edumail.edu.rs",
                                "emails": ["seed@edumail.edu.rs"],
                                "captcha": None,
                            },
                            "checksum": "actions-checksum-2",
                        },
                    }
                ),
            ),
        ],
        cookies={"XSRF-TOKEN": "csrf-token"},
    )
    client = EdumailClient(transport=transport)

    client.set_domain("neo.oxfor.edu.pl")

    request_payload = transport.requests[1]["json_data"]
    assert request_payload["updates"][0]["type"] == "callMethod"
    assert request_payload["updates"][0]["payload"]["method"] == "setDomain"
    assert request_payload["updates"][0]["payload"]["params"] == ["neo.oxfor.edu.pl"]
    assert transport.requests[1]["headers"]["X-CSRF-TOKEN"] == "meta-csrf-token"
    assert transport.requests[1]["headers"]["Referer"] == "https://edumail.su/mailbox"


def test_create_email_reloads_mailbox_after_redirect() -> None:
    transport = FakeTransport(
        [
            QueuedResponse("GET", "https://edumail.su/mailbox", html_response(mailbox_html())),
            QueuedResponse(
                "POST",
                "https://edumail.su/livewire/message/frontend.actions",
                json_response(
                    {
                        "effects": {"redirect": "https://edumail.su/mailbox"},
                        "serverMemo": {
                            "data": {
                                "in_app": False,
                                "user": "alice",
                                "domain": "edumail.edu.rs",
                                "domains": ["edumail.edu.rs", "neo.oxfor.edu.pl"],
                                "email": "alice@edumail.edu.rs",
                                "emails": ["seed@edumail.edu.rs", "alice@edumail.edu.rs"],
                                "captcha": None,
                            },
                            "checksum": "actions-checksum-3",
                        },
                    }
                ),
            ),
            QueuedResponse(
                "GET",
                "https://edumail.su/mailbox",
                html_response(mailbox_html(current_email="alice@edumail.edu.rs")),
            ),
        ],
        cookies={"XSRF-TOKEN": "csrf-token"},
    )
    client = EdumailClient(transport=transport)

    result = client.create_email("alice")

    assert result.email == "alice@edumail.edu.rs"
    assert "alice@edumail.edu.rs" in result.emails
    assert client.current_email == "alice@edumail.edu.rs"
    request_payload = transport.requests[1]["json_data"]
    assert request_payload["updates"][0]["type"] == "syncInput"
    assert request_payload["updates"][0]["payload"]["name"] == "user"
    assert request_payload["updates"][0]["payload"]["value"] == "alice"
    assert request_payload["updates"][1]["payload"]["method"] == "create"


def test_fetch_messages_syncs_email_then_fetches_mailbox() -> None:
    transport = FakeTransport(
        [
            QueuedResponse("GET", "https://edumail.su/mailbox", html_response(mailbox_html())),
            QueuedResponse(
                "POST",
                "https://edumail.su/livewire/message/frontend.app",
                json_response(
                    {
                        "effects": {"html": None, "dirty": []},
                        "serverMemo": {
                            "checksum": "app-checksum-2",
                        },
                    }
                ),
            ),
            QueuedResponse(
                "POST",
                "https://edumail.su/livewire/message/frontend.app",
                json_response(
                    {
                        "effects": {
                            "html": "<main>mailbox</main>",
                            "dispatches": [{"event": "stopLoader", "data": None}],
                            "dirty": ["initial"],
                        },
                        "serverMemo": {
                            "data": {
                                "messages": [
                                    {
                                        "id": 2066455,
                                        "subject": "Your ChatGPT code is 373837",
                                        "sender_name": None,
                                        "sender_email": "noreply@tm.openai.com",
                                        "timestamp": {
                                            "date": "2026-04-18 04:00:06.000000",
                                            "timezone_type": 1,
                                            "timezone": "+00:00",
                                        },
                                        "date": "18 Apr 2026 04:00 AM",
                                        "datediff": "9 seconds ago",
                                        "content": "<html>mail</html>",
                                    }
                                ],
                                "initial": False,
                            },
                            "checksum": "app-checksum-3",
                        },
                    }
                ),
            ),
        ],
        cookies={"XSRF-TOKEN": "csrf-token"},
    )
    client = EdumailClient(transport=transport)

    state = client.fetch_messages(email="box@neo.oxfor.edu.pl")

    assert state.email == "box@neo.oxfor.edu.pl"
    assert len(state.messages) == 1
    assert state.messages[0].sender_email == "noreply@tm.openai.com"
    sync_request = transport.requests[1]["json_data"]
    fetch_request = transport.requests[2]["json_data"]
    assert sync_request["updates"][0]["payload"]["event"] == "syncEmail"
    assert fetch_request["updates"][0]["payload"]["event"] == "fetchMessages"


def test_get_speculation_rules() -> None:
    transport = FakeTransport(
        [
            QueuedResponse(
                "GET",
                "https://edumail.su/cdn-cgi/speculation",
                json_response({"prefetch": [{"eagerness": "conservative", "source": "document"}]}),
            )
        ]
    )
    client = EdumailClient(transport=transport)

    data = client.get_speculation_rules()

    assert data["prefetch"][0]["source"] == "document"


def html_response(content: str) -> HttpResponse:
    return HttpResponse(
        status_code=200,
        headers={"Content-Type": "text/html; charset=utf-8"},
        body=content.encode("utf-8"),
        url="https://edumail.su/mailbox",
    )


def json_response(payload: dict[str, Any]) -> HttpResponse:
    return HttpResponse(
        status_code=200,
        headers={"Content-Type": "application/json; charset=utf-8"},
        body=json.dumps(payload).encode("utf-8"),
        url="https://edumail.su/api",
    )


def mailbox_html(current_email: str = "seed@edumail.edu.rs") -> str:
    actions_component = {
        "fingerprint": {
            "id": "actions-id",
            "name": "frontend.actions",
            "locale": "en",
            "path": "mailbox",
            "method": "GET",
            "v": "acj",
        },
        "serverMemo": {
            "children": [],
            "errors": [],
            "htmlHash": "actions-hash",
            "data": {
                "in_app": False,
                "user": None,
                "domain": "edumail.edu.rs",
                "domains": ["edumail.edu.rs", "neo.oxfor.edu.pl"],
                "email": current_email,
                "emails": ["seed@edumail.edu.rs"],
                "captcha": None,
            },
            "dataMeta": [],
            "checksum": "actions-checksum-1",
        },
        "effects": {"html": None},
    }
    app_component = {
        "fingerprint": {
            "id": "app-id",
            "name": "frontend.app",
            "locale": "en",
            "path": "mailbox",
            "method": "GET",
            "v": "acj",
        },
        "serverMemo": {
            "children": [],
            "errors": [],
            "htmlHash": "app-hash",
            "data": {
                "messages": [],
                "deleted": [],
                "error": "",
                "email": current_email,
                "initial": True,
                "overflow": False,
            },
            "dataMeta": [],
            "checksum": "app-checksum-1",
        },
        "effects": {"html": None},
    }
    return (
        "<html><head><meta name=\"csrf-token\" content=\"meta-csrf-token\"></head><body>"
        f"<div wire:id=\"actions-id\" wire:initial-data=\"{escape_json(actions_component)}\"></div>"
        f"<div wire:id=\"app-id\" wire:initial-data=\"{escape_json(app_component)}\"></div>"
        "</body></html>"
    )


def root_html() -> str:
    actions_component = {
        "fingerprint": {
            "id": "actions-id",
            "name": "frontend.actions",
            "locale": "en",
            "path": "/",
            "method": "GET",
            "v": "acj",
        },
        "serverMemo": {
            "children": [],
            "errors": [],
            "htmlHash": "actions-hash",
            "data": {
                "in_app": True,
                "user": None,
                "domain": "edumail.edu.rs",
                "domains": ["edumail.edu.rs", "neo.oxfor.edu.pl"],
                "email": None,
                "emails": [],
                "captcha": None,
            },
            "dataMeta": [],
            "checksum": "actions-checksum-1",
        },
        "effects": {"listeners": ["syncEmail", "checkReCaptcha3"]},
    }
    page_component = {
        "fingerprint": {
            "id": "page-id",
            "name": "frontend.page",
            "locale": "en",
            "path": "/",
            "method": "GET",
            "v": "acj",
        },
        "serverMemo": {
            "children": [],
            "errors": [],
            "htmlHash": "page-hash",
            "data": {"page": []},
            "dataMeta": [],
            "checksum": "page-checksum-1",
        },
        "effects": {"listeners": []},
    }
    return (
        "<html><head><meta name=\"csrf-token\" content=\"meta-csrf-token\"></head><body>"
        f"<div wire:id=\"actions-id\" wire:initial-data=\"{escape_json(actions_component)}\"></div>"
        f"<div wire:id=\"page-id\" wire:initial-data=\"{escape_json(page_component)}\"></div>"
        "</body></html>"
    )


def escape_json(payload: dict[str, Any]) -> str:
    return html.escape(json.dumps(payload), quote=True)
