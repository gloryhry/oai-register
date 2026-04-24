from __future__ import annotations

import json
from http.cookiejar import CookieJar
from typing import Any
from urllib import parse, request
from urllib.error import HTTPError, URLError

from .exceptions import EdumailTransportError
from .models import HttpResponse


class BaseTransport:
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_data: dict[str, Any] | None = None,
        data: bytes | None = None,
    ) -> HttpResponse:
        raise NotImplementedError

    def get_cookie(self, name: str) -> str | None:
        raise NotImplementedError


class UrllibTransport(BaseTransport):
    def __init__(self, timeout: float = 30.0, user_agent: str | None = None) -> None:
        self.timeout = timeout
        self.cookie_jar = CookieJar()
        self.opener = request.build_opener(request.HTTPCookieProcessor(self.cookie_jar))
        self.user_agent = user_agent or (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        )

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_data: dict[str, Any] | None = None,
        data: bytes | None = None,
    ) -> HttpResponse:
        request_headers = {"User-Agent": self.user_agent}
        if headers:
            request_headers.update(headers)

        body = data
        if json_data is not None:
            body = json.dumps(json_data).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")

        prepared = request.Request(url=url, data=body, headers=request_headers, method=method.upper())
        try:
            with self.opener.open(prepared, timeout=self.timeout) as response:
                return HttpResponse(
                    status_code=int(response.status),
                    headers={key: value for key, value in response.headers.items()},
                    body=response.read(),
                    url=response.geturl(),
                )
        except HTTPError as error:
            body = error.read()
            raise EdumailTransportError(
                f"HTTP {error.code} 请求失败: {error.reason} ({url}) | body={body.decode('utf-8', errors='replace')}"
            ) from error
        except URLError as error:
            raise EdumailTransportError(f"请求失败: {error.reason} ({url})") from error

    def get_cookie(self, name: str) -> str | None:
        for cookie in self.cookie_jar:
            if cookie.name == name:
                return parse.unquote(cookie.value)
        return None
