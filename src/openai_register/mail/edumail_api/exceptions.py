class EdumailApiError(Exception):
    """内置 temp-edumail 客户端基础异常。"""


class EdumailTransportError(EdumailApiError):
    """HTTP 传输或会话层异常。"""


class EdumailProtocolError(EdumailApiError):
    """Livewire 协议状态不一致或响应结构异常。"""


class ComponentNotFoundError(EdumailProtocolError):
    """页面中未找到目标 Livewire 组件。"""
