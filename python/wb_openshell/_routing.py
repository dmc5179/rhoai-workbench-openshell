"""Route TLS connections to an internal address while preserving public authority."""

from __future__ import annotations

import ssl
from typing import Any
from urllib.parse import urlsplit

import httpx

from .errors import ConfigurationError


def parse_connect_address(value: str) -> tuple[str, int, str]:
    if not isinstance(value, str) or not value or value != value.strip() or "://" in value:
        raise ConfigurationError("connect address must be a host and port without a scheme")
    parsed = urlsplit(f"//{value}")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ConfigurationError(
            "connect address port must be an integer from 1 through 65535"
        ) from exc
    if (
        not parsed.hostname
        or port is None
        or not 1 <= port <= 65535
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise ConfigurationError("connect address must be a host and port without a scheme or path")
    return parsed.hostname, port, value


class AuthorityRoutingTransport(httpx.BaseTransport):
    """Connect to one address while retaining the request Host and TLS SNI."""

    def __init__(
        self,
        connect_address: str,
        *,
        allowed_host: str,
        allowed_port: int,
        verify: ssl.SSLContext | str | bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._host, self._port, _ = parse_connect_address(connect_address)
        self._allowed_host = allowed_host
        self._allowed_port = allowed_port
        self._transport = transport or httpx.HTTPTransport(verify=verify)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        request_port = request.url.port or {"https": 443, "http": 80}.get(request.url.scheme)
        if request.url.host != self._allowed_host or request_port != self._allowed_port:
            raise ConfigurationError(
                "routed request authority differs from the authority allowed at construction"
            )
        headers = request.headers.copy()
        headers["host"] = request.url.netloc.decode("ascii")
        extensions: dict[str, Any] = dict(request.extensions)
        extensions["sni_hostname"] = request.url.host
        routed = httpx.Request(
            request.method,
            request.url.copy_with(host=self._host, port=self._port),
            headers=headers,
            stream=request.stream,
            extensions=extensions,
        )
        return self._transport.handle_request(routed)

    def close(self) -> None:
        self._transport.close()
