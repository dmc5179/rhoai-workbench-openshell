"""Token providers for workbench-to-gateway authentication."""

from __future__ import annotations

import base64
import json
import os
import ssl
import threading
import time
import warnings
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from ._routing import AuthorityRoutingTransport
from .errors import AuthenticationError, ConfigurationError, RefreshTokenRejectedError

CLIENT_ASSERTION_TYPE = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"


def _httpx_verify(verify: str | os.PathLike[str] | bool) -> ssl.SSLContext | bool:
    if verify is not True:
        if isinstance(verify, (str, os.PathLike)):
            return ssl.create_default_context(cafile=os.fspath(verify))
        return verify
    ca_file = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE")
    return ssl.create_default_context(cafile=ca_file) if ca_file else True


class KubernetesSATokenProvider:
    """Exchange a freshly read projected Kubernetes SA JWT for an access token."""

    def __init__(
        self,
        token_url: str,
        client_id: str,
        sa_token_path: str | os.PathLike[str],
        audience_hint: str | None = None,
        verify: str | os.PathLike[str] | bool = True,
        refresh_margin: float = 30,
        connect_address: str | None = None,
        *,
        allow_insecure_for_tests: bool = False,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        parsed = urlsplit(token_url)
        if parsed.scheme != "https" and not (allow_insecure_for_tests and parsed.scheme == "http"):
            raise ConfigurationError("token_url must use HTTPS")
        if verify is False and not allow_insecure_for_tests:
            raise ConfigurationError("TLS certificate verification may be disabled only in tests")
        if not parsed.netloc:
            raise ConfigurationError("token_url must be an absolute URL")
        if refresh_margin < 0:
            raise ConfigurationError("refresh_margin must not be negative")
        self._token_url = token_url
        self._client_id = client_id
        self._sa_token_path = Path(sa_token_path)
        self._audience_hint = audience_hint
        self._refresh_margin = float(refresh_margin)
        self._clock = clock
        self._lock = threading.Lock()
        self._access_token: str | None = None
        self._refresh_at = 0.0
        verified = _httpx_verify(verify)
        if connect_address:
            transport = AuthorityRoutingTransport(
                connect_address,
                allowed_host=parsed.hostname or "",
                allowed_port=parsed.port or (443 if parsed.scheme == "https" else 80),
                verify=verified,
                transport=transport,
            )
        self._client = httpx.Client(verify=verified, transport=transport, timeout=15.0)

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(token_url={self._token_url!r}, "
            f"client_id={self._client_id!r}, sa_token_path={str(self._sa_token_path)!r}, "
            "access_token=<redacted>, client_assertion=<redacted>)"
        )

    def __call__(self) -> str:
        now = self._clock()
        if self._access_token is not None and now < self._refresh_at:
            return self._access_token
        with self._lock:
            now = self._clock()
            if self._access_token is not None and now < self._refresh_at:
                return self._access_token
            try:
                assertion = self._sa_token_path.read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise AuthenticationError("could not read projected service-account token") from exc
            if not assertion:
                raise AuthenticationError("projected service-account token file is empty")
            form = {
                "grant_type": "client_credentials",
                "client_assertion_type": CLIENT_ASSERTION_TYPE,
                "client_assertion": assertion,
            }
            # RHBK's federated-jwt authenticator finds the client from the
            # assertion's issuer and subject. Sending client_id makes RHBK
            # compare it with the JWT sub and reject the request
            # ("client_id parameter does not match sub claim"; live 2026-12-23).
            if self._audience_hint:
                form["audience"] = self._audience_hint
            try:
                response = self._client.post(self._token_url, data=form)
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise AuthenticationError(
                    f"token endpoint rejected client assertion (HTTP {exc.response.status_code})"
                ) from None
            except httpx.HTTPError as exc:
                raise AuthenticationError("token endpoint request failed") from exc
            try:
                payload = response.json()
                access_token = payload["access_token"]
                expires_in = float(payload["expires_in"])
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                raise AuthenticationError(
                    "token endpoint returned an invalid token response"
                ) from None
            if not isinstance(access_token, str) or not access_token:
                raise AuthenticationError("token endpoint returned an invalid access token")
            lifetime = max(0.0, expires_in - self._refresh_margin)
            self._access_token = access_token
            self._refresh_at = self._clock() + lifetime
            return access_token

    def close(self) -> None:
        self._client.close()


def _decode_jwt_segment(segment: str) -> dict[str, object] | None:
    try:
        padded = segment + "=" * (-len(segment) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        value = json.loads(decoded)
    except (ValueError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _jwt_metadata(token: str) -> tuple[dict[str, object], dict[str, object]] | None:
    parts = token.split(".")
    if len(parts) != 3:
        return None
    header = _decode_jwt_segment(parts[0])
    claims = _decode_jwt_segment(parts[1])
    return (header, claims) if header is not None and claims is not None else None


class StaticAccessTokenProvider:
    """Read an access token from a file or environment variable on every call."""

    def __init__(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        env_var: str | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if (path is None) == (env_var is None):
            raise ConfigurationError("set exactly one of path or env_var")
        self._path = Path(path) if path is not None else None
        self._env_var = env_var
        self._clock = clock
        self._warned_expired = False
        self._warning_lock = threading.Lock()

    def __repr__(self) -> str:
        source = str(self._path) if self._path is not None else f"env:{self._env_var}"
        return f"{type(self).__name__}(source={source!r}, token=<redacted>)"

    def __call__(self) -> str:
        try:
            token = (
                self._path.read_text(encoding="utf-8")
                if self._path is not None
                else os.environ.get(self._env_var or "", "")
            ).strip()
        except OSError as exc:
            raise AuthenticationError("could not read static access-token file") from exc
        if not token:
            raise AuthenticationError("static access token is empty or missing")
        metadata = _jwt_metadata(token)
        if metadata is not None:
            header, claims = metadata
            token_type = str(claims.get("typ", header.get("typ", ""))).casefold()
            if "refresh" in token_type:
                raise RefreshTokenRejectedError(
                    "refresh tokens are not accepted; supply an access token"
                )
            exp = claims.get("exp")
            if isinstance(exp, (int, float)) and exp < self._clock():
                with self._warning_lock:
                    if not self._warned_expired:
                        warnings.warn(
                            "static access token JWT is expired", RuntimeWarning, stacklevel=2
                        )
                        self._warned_expired = True
        return token
