"""内置的 edumail.su 临时邮箱客户端实现。"""

from .client import EdumailClient
from .exceptions import (
    ComponentNotFoundError,
    EdumailApiError,
    EdumailProtocolError,
    EdumailTransportError,
)
from .models import (
    EmailOperationResult,
    HttpResponse,
    LivewireComponentSnapshot,
    LivewireResponse,
    MailMessage,
    MailboxPage,
    MailboxState,
    Timestamp,
)
from .transport import BaseTransport, UrllibTransport

__all__ = [
    "BaseTransport",
    "ComponentNotFoundError",
    "EdumailApiError",
    "EdumailClient",
    "EdumailProtocolError",
    "EdumailTransportError",
    "EmailOperationResult",
    "HttpResponse",
    "LivewireComponentSnapshot",
    "LivewireResponse",
    "MailMessage",
    "MailboxPage",
    "MailboxState",
    "Timestamp",
    "UrllibTransport",
]
