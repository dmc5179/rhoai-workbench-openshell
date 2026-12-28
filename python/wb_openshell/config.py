"""Environment contract used by phase P5 workbench manifests."""

from __future__ import annotations

import os
from collections.abc import Mapping

from .auth import KubernetesSATokenProvider, StaticAccessTokenProvider
from .client import SandboxRunner, SandboxSpec
from .errors import ConfigurationError


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ConfigurationError(f"{name} is required")
    return value


def from_env(
    env: Mapping[str, str] | None = None,
    *,
    template: str | None = None,
    spec: SandboxSpec | None = None,
    sdk_client_factory: object | None = None,
) -> SandboxRunner:
    """Build a runner from the stable P5 environment-variable contract."""
    values = os.environ if env is None else env
    endpoint = _required(values, "OPENSHELL_ENDPOINT")
    workspace = _required(values, "OPENSHELL_WORKSPACE")
    connect_address = values.get("OPENSHELL_GATEWAY_CONNECT_ADDRESS", "").strip() or None
    mode = values.get("OPENSHELL_AUTH_MODE", "sa").strip().casefold()
    if mode == "sa":
        provider = KubernetesSATokenProvider(
            token_url=_required(values, "OPENSHELL_TOKEN_URL"),
            client_id=_required(values, "OPENSHELL_CLIENT_ID"),
            sa_token_path=values.get("OPENSHELL_SA_TOKEN_PATH", "/var/run/secrets/openshell/token"),
            connect_address=connect_address,
        )
    elif mode == "static":
        provider = StaticAccessTokenProvider(path=_required(values, "OPENSHELL_STATIC_TOKEN_FILE"))
    else:
        raise ConfigurationError("OPENSHELL_AUTH_MODE must be 'sa' or 'static'")
    allowed = tuple(
        item.strip()
        for item in values.get("OPENSHELL_ALLOWED_TEMPLATES", "").split(",")
        if item.strip()
    )
    return SandboxRunner(
        endpoint=endpoint,
        workspace=workspace,
        token_provider=provider,
        ca_path=values.get("OPENSHELL_GATEWAY_CA") or None,
        template=template,
        allowed_templates=allowed,
        spec=spec,
        connect_address=connect_address,
        sdk_client_factory=sdk_client_factory,  # type: ignore[arg-type]
    )
