"""Version-pinned OpenShell SDK connection adapter for an internal router target."""

from __future__ import annotations

from collections.abc import Callable
from importlib.metadata import version
from typing import Any
from urllib.parse import urlsplit

from ._routing import parse_connect_address
from .errors import ConfigurationError


def create_routed_sandbox_client(
    *,
    authority: str,
    connect_address: str,
    tls: Any,
    bearer_token: str | Callable[[], str] | None,
    timeout: float,
) -> Any:
    """Build 0.1.3's client with a distinct TCP target and TLS/HTTP2 authority.

    OpenShell 0.1.3 does not expose gRPC channel options. This deliberately
    small adapter mirrors its constructor and fails closed for any other SDK
    version instead of silently depending on changed private internals.
    """
    if version("openshell") != "0.1.3":
        raise ConfigurationError("internal-router connection requires openshell==0.1.3")

    from openshell import SandboxClient
    from openshell import sandbox as sdk

    _, _, target = parse_connect_address(connect_address)
    authority_host = urlsplit(f"//{authority}").hostname
    if not authority_host:
        raise ConfigurationError("gateway authority must contain a host")

    credentials = sdk.grpc.ssl_channel_credentials(
        root_certificates=(tls.ca_path.read_bytes() if tls.ca_path else None),
        private_key=(tls.key_path.read_bytes() if tls.key_path else None),
        certificate_chain=(tls.cert_path.read_bytes() if tls.cert_path else None),
    )
    channel = sdk.grpc.secure_channel(
        target,
        credentials,
        options=(
            ("grpc.ssl_target_name_override", authority_host),
            ("grpc.default_authority", authority_host),
        ),
    )
    provider = sdk._normalize_bearer(bearer_token)
    if provider is not None:
        channel = sdk.grpc.intercept_channel(
            channel,
            sdk._BearerAuthInterceptor(provider),
        )

    client = object.__new__(SandboxClient)
    client._endpoint = authority
    client._timeout = timeout
    client._cluster_name = None
    client._bearer_close = None
    client._channel = channel
    client._stub = sdk.openshell_pb2_grpc.OpenShellStub(
        sdk._error_mapping_channel(channel)
    )
    return client
