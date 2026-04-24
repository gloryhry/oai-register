from __future__ import annotations

import json
import re
import secrets
import time
from dataclasses import replace
from typing import Any
from urllib.parse import urljoin

from .exceptions import EdumailProtocolError
from .livewire import parse_mailbox_page
from .models import EmailOperationResult, LivewireComponentSnapshot, LivewireResponse, MailboxPage, MailboxState
from .transport import BaseTransport, UrllibTransport

JsonDict = dict[str, Any]


class EdumailClient:
    def __init__(
        self,
        base_url: str = "https://edumail.su",
        *,
        transport: BaseTransport | None = None,
        mailbox_path: str = "/mailbox",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.mailbox_path = mailbox_path
        self.transport = transport or UrllibTransport()
        self._page: MailboxPage | None = None
        self._components: dict[str, LivewireComponentSnapshot] = {}
        self._csrf_token: str | None = None
        self._page_url: str | None = None

    def bootstrap(self) -> MailboxPage:
        response = self.transport.request(
            "GET",
            self._url(self.mailbox_path),
            headers={"Accept": "text/html,application/xhtml+xml"},
        )
        page = parse_mailbox_page(response.text)
        self._page = page
        self._components = dict(page.components)
        self._csrf_token = _extract_meta_csrf_token(response.text) or self.transport.get_cookie("XSRF-TOKEN")
        self._page_url = response.url
        return page

    def get_mailbox_page(self) -> MailboxPage:
        return self.bootstrap()

    def get_speculation_rules(self) -> JsonDict:
        response = self.transport.request(
            "GET",
            self._url("/cdn-cgi/speculation"),
            headers={"Accept": "application/json"},
        )
        return response.json()

    def post_funding_choices(
        self,
        url: str,
        *,
        body: bytes | str = b"",
        headers: dict[str, str] | None = None,
    ):
        payload = body.encode("utf-8") if isinstance(body, str) else body
        return self.transport.request("POST", url, headers=headers, data=payload)

    def post_frontend_actions(self, payload: JsonDict) -> LivewireResponse:
        return self._post_livewire_message("frontend.actions", payload)

    def post_frontend_app(self, payload: JsonDict) -> LivewireResponse:
        return self._post_livewire_message("frontend.app", payload)

    def set_domain(self, domain: str) -> LivewireResponse:
        return self._send_component_message(
            "frontend.actions",
            [self._call_method_update("setDomain", [domain])],
        )

    def create_email(self, username: str, *, domain: str | None = None, reload_mailbox: bool = True) -> EmailOperationResult:
        if domain:
            self.set_domain(domain)
        response = self._send_component_message(
            "frontend.actions",
            [
                self._sync_input_update("user", username),
                self._call_method_update("create", []),
            ],
        )
        result = self._build_email_operation_result(response)
        if reload_mailbox and response.redirect:
            self.bootstrap()
        return result

    def create_random_email(self, *, domain: str | None = None, reload_mailbox: bool = True) -> EmailOperationResult:
        if domain:
            self.set_domain(domain)
        response = self._send_component_message(
            "frontend.actions",
            [self._call_method_update("random", [])],
        )
        result = self._build_email_operation_result(response)
        if reload_mailbox and response.redirect:
            self.bootstrap()
        return result

    def sync_action_email(self, email: str) -> LivewireResponse:
        response = self._send_component_message(
            "frontend.actions",
            [self._fire_event_update("syncEmail", [email])],
        )
        self._set_component_email("frontend.actions", email)
        return response

    def sync_mailbox_email(self, email: str) -> LivewireResponse:
        response = self._send_component_message(
            "frontend.app",
            [self._fire_event_update("syncEmail", [email])],
        )
        self._set_component_email("frontend.app", email)
        return response

    def fetch_messages(self, *, email: str | None = None, sync_email: bool = True) -> MailboxState:
        if email and sync_email:
            self.sync_mailbox_email(email)
        self._send_component_message(
            "frontend.app",
            [self._fire_event_update("fetchMessages", [])],
        )
        state = self.app_component.mailbox_state
        if not state:
            raise EdumailProtocolError("fetchMessages 响应中缺少 mailbox state。")
        return state

    def poll_messages(
        self,
        *,
        email: str | None = None,
        interval_seconds: float = 5.0,
        timeout_seconds: float = 60.0,
        sync_email: bool = True,
    ) -> MailboxState:
        deadline = time.monotonic() + timeout_seconds
        while True:
            state = self.fetch_messages(email=email, sync_email=sync_email)
            if state.messages:
                return state
            if time.monotonic() >= deadline:
                raise TimeoutError("在指定时间内未轮询到任何邮件。")
            if email:
                sync_email = False
            time.sleep(interval_seconds)

    @property
    def actions_component(self) -> LivewireComponentSnapshot:
        return self._ensure_component("frontend.actions")

    @property
    def app_component(self) -> LivewireComponentSnapshot:
        return self._ensure_component("frontend.app")

    @property
    def current_email(self) -> str | None:
        app_component = self._components.get("frontend.app")
        if app_component:
            app_state = app_component.mailbox_state
            if app_state and app_state.email:
                return app_state.email
        actions_data = self.actions_component.server_memo.get("data", {})
        email = actions_data.get("email")
        return str(email) if email else None

    @property
    def available_domains(self) -> tuple[str, ...]:
        domains = self.actions_component.server_memo.get("data", {}).get("domains", [])
        return tuple(str(item) for item in domains)

    def _build_email_operation_result(self, response: LivewireResponse) -> EmailOperationResult:
        data = response.server_memo.get("data", {})
        email = data.get("email")
        if not email:
            raise EdumailProtocolError("邮箱创建响应中缺少 email 字段。")
        emails = tuple(str(item) for item in data.get("emails", []))
        domain = data.get("domain")
        return EmailOperationResult(
            email=str(email),
            domain=str(domain) if domain else None,
            emails=emails,
            response=response,
        )

    def _post_livewire_message(self, endpoint: str, payload: JsonDict) -> LivewireResponse:
        component = self._ensure_component(endpoint)
        response = self.transport.request(
            "POST",
            self._url(f"/livewire/message/{endpoint}"),
            headers=self._livewire_headers(component),
            json_data=payload,
        )
        try:
            return LivewireResponse.from_dict(response.json())
        except json.JSONDecodeError as error:
            raise EdumailProtocolError(f"Livewire 响应不是有效 JSON: {response.text[:200]}") from error

    def _send_component_message(self, component_name: str, updates: list[JsonDict]) -> LivewireResponse:
        component = self._ensure_component(component_name)
        payload = component.build_payload(updates)
        response = self._post_livewire_message(component_name, payload)
        self._components[component_name] = component.apply_response(response)
        if self._page:
            self._page.components[component_name] = self._components[component_name]
        return response

    def _ensure_component(self, name: str) -> LivewireComponentSnapshot:
        if name not in self._components:
            self.bootstrap()
        if name not in self._components:
            raise EdumailProtocolError(f"Livewire 组件不存在: {name}")
        return self._components[name]

    def _set_component_email(self, component_name: str, email: str) -> None:
        component = self._components.get(component_name)
        if not component:
            return
        server_memo = dict(component.server_memo)
        data = dict(server_memo.get("data", {}))
        data["email"] = email
        server_memo["data"] = data
        updated_component = replace(component, server_memo=server_memo)
        self._components[component_name] = updated_component
        if self._page:
            self._page.components[component_name] = updated_component

    def _livewire_headers(self, component: LivewireComponentSnapshot) -> dict[str, str]:
        csrf_token = self._csrf_token or self.transport.get_cookie("XSRF-TOKEN")
        referer = self._page_url or self._url(str(component.fingerprint.get("path", self.mailbox_path)))
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Origin": self.base_url,
            "Referer": referer,
            "X-Livewire": "true",
            "X-Requested-With": "XMLHttpRequest",
        }
        if csrf_token:
            headers["X-CSRF-TOKEN"] = csrf_token
        return headers

    def _url(self, path: str) -> str:
        return urljoin(f"{self.base_url}/", path.lstrip("/"))

    @staticmethod
    def _call_method_update(method: str, params: list[Any]) -> JsonDict:
        return {
            "type": "callMethod",
            "payload": {"id": _random_update_id(), "method": method, "params": params},
        }

    @staticmethod
    def _sync_input_update(name: str, value: Any) -> JsonDict:
        return {
            "type": "syncInput",
            "payload": {"id": _random_update_id(), "name": name, "value": value},
        }

    @staticmethod
    def _fire_event_update(event: str, params: list[Any]) -> JsonDict:
        return {
            "type": "fireEvent",
            "payload": {"id": _random_update_id(), "event": event, "params": params},
        }


def _random_update_id() -> str:
    return secrets.token_hex(2)


def _extract_meta_csrf_token(html_text: str) -> str | None:
    match = re.search(r'<meta\s+name="csrf-token"\s+content="([^"]+)"', html_text, re.IGNORECASE)
    if not match:
        return None
    return match.group(1)
