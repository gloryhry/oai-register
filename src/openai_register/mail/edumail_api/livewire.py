from __future__ import annotations

import html
import json
from html.parser import HTMLParser

from .exceptions import ComponentNotFoundError, EdumailProtocolError
from .models import LivewireComponentSnapshot, MailboxPage


class _LivewireComponentParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.components: dict[str, LivewireComponentSnapshot] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {name: value for name, value in attrs}
        component_id = attributes.get("wire:id")
        initial_data = attributes.get("wire:initial-data")
        if not component_id or not initial_data:
            return

        decoded = html.unescape(initial_data)
        payload = json.loads(decoded)
        component = LivewireComponentSnapshot(
            component_id=component_id,
            fingerprint=dict(payload.get("fingerprint", {})),
            server_memo=dict(payload.get("serverMemo", {})),
            effects=dict(payload.get("effects", {})),
            raw=payload,
        )
        if component.name:
            self.components[component.name] = component


def parse_mailbox_page(html_text: str) -> MailboxPage:
    parser = _LivewireComponentParser()
    parser.feed(html_text)
    if not parser.components:
        raise EdumailProtocolError("未能从 /mailbox 页面解析到任何 Livewire 组件。")
    return MailboxPage(html=html_text, components=parser.components)


def get_component(page: MailboxPage, name: str) -> LivewireComponentSnapshot:
    component = page.components.get(name)
    if not component:
        raise ComponentNotFoundError(f"Livewire 组件不存在: {name}")
    return component
