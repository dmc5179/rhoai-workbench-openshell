from __future__ import annotations

import base64
import json
import logging
import warnings

import httpx
import pytest
from wb_openshell._routing import AuthorityRoutingTransport
from wb_openshell.auth import (
    CLIENT_ASSERTION_TYPE,
    KubernetesSATokenProvider,
    StaticAccessTokenProvider,
)
from wb_openshell.errors import (
    AuthenticationError,
    ConfigurationError,
    RefreshTokenRejectedError,
)


def _jwt(
    header: dict[str, object], claims: dict[str, object], marker: str = "signature"
) -> str:
    def encode(value: dict[str, object]) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{encode(header)}.{encode(claims)}.{marker}"


def test_sa_exchange_reloads_assertion_after_cache_margin(tmp_path):
    assertion_file = tmp_path / "token"
    assertion_file.write_text("assertion-one")
    clock = [100.0]
    requests: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        form = dict(item.split("=", 1) for item in request.content.decode().split("&"))
        decoded = {
            key: httpx.QueryParams(f"x={value}")["x"] for key, value in form.items()
        }
        requests.append(decoded)
        return httpx.Response(
            200,
            json={"access_token": f"access-{len(requests)}", "expires_in": 60},
        )

    provider = KubernetesSATokenProvider(
        "https://idp.example.test/token",
        "workbench-client",
        assertion_file,
        audience_hint="gateway-a",
        refresh_margin=10,
        transport=httpx.MockTransport(handler),
        clock=lambda: clock[0],
    )
    assert provider() == "access-1"
    assertion_file.write_text("assertion-two")
    clock[0] = 149
    assert provider() == "access-1"
    clock[0] = 150
    assert provider() == "access-2"
    assert [request["client_assertion"] for request in requests] == [
        "assertion-one",
        "assertion-two",
    ]
    assert requests[0] == {
        "grant_type": "client_credentials",
        "client_assertion_type": CLIENT_ASSERTION_TYPE,
        "client_assertion": "assertion-one",
        "audience": "gateway-a",
    }


def test_sa_exchange_routes_tcp_but_preserves_host_and_sni(tmp_path):
    assertion_file = tmp_path / "token"
    assertion_file.write_text("assertion")
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"access_token": "access", "expires_in": 60})

    provider = KubernetesSATokenProvider(
        "https://idp.example.test/realms/lab/token",
        "client",
        assertion_file,
        connect_address="router-internal-default.openshift-ingress.svc:443",
        transport=httpx.MockTransport(handler),
    )
    assert provider() == "access"
    assert captured[0].url.host == "router-internal-default.openshift-ingress.svc"
    assert captured[0].headers["host"] == "idp.example.test"
    assert captured[0].extensions["sni_hostname"] == "idp.example.test"


@pytest.mark.parametrize(
    "url",
    ["https://other.example.test/token", "https://idp.example.test:8443/token"],
)
def test_authority_routing_rejects_unexpected_host_or_port(url):
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200)

    transport = AuthorityRoutingTransport(
        "router-internal-default.openshift-ingress.svc:443",
        allowed_host="idp.example.test",
        allowed_port=443,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ConfigurationError, match="authority differs"):
        transport.handle_request(httpx.Request("POST", url))
    assert not called


def test_sa_exchange_http_error_does_not_leak_tokens(tmp_path, caplog):
    marker = "MARKER-ASSERTION-SECRET"
    response_marker = "MARKER-RESPONSE-TOKEN"
    assertion_file = tmp_path / "token"
    assertion_file.write_text(marker)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f'{{"access_token":"{response_marker}"}}')

    provider = KubernetesSATokenProvider(
        "https://idp.example.test/token",
        "client",
        assertion_file,
        transport=httpx.MockTransport(handler),
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(AuthenticationError) as caught:
        provider()
    rendered = f"{caught.value!s} {caught.value!r} {provider!r} {caplog.text}"
    assert marker not in rendered
    assert response_marker not in rendered
    assert "HTTP 401" in str(caught.value)


def test_sa_exchange_rejects_plain_http(tmp_path):
    with pytest.raises(ConfigurationError, match="HTTPS"):
        KubernetesSATokenProvider(
            "http://idp.example.test/token", "client", tmp_path / "token"
        )


def test_sa_exchange_rejects_disabled_tls_verification(tmp_path):
    with pytest.raises(ConfigurationError, match="verification"):
        KubernetesSATokenProvider(
            "https://idp.example.test/token", "client", tmp_path / "token", verify=False
        )


def test_sa_exchange_allows_http_only_with_explicit_test_switch(tmp_path):
    provider = KubernetesSATokenProvider(
        "http://idp.example.test/token",
        "client",
        tmp_path / "token",
        allow_insecure_for_tests=True,
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200, json={"access_token": "a", "expires_in": 60}
            )
        ),
    )
    tmp_path.joinpath("token").write_text("assertion")
    assert provider() == "a"


def test_static_provider_rereads_file_and_warns_once_for_expired_jwt(tmp_path):
    path = tmp_path / "access-token"
    expired = _jwt({"alg": "none"}, {"exp": 1, "typ": "Bearer"})
    path.write_text(expired)
    provider = StaticAccessTokenProvider(path, clock=lambda: 2)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert provider() == expired
        assert provider() == expired
    assert len(caught) == 1
    path.write_text("new-opaque-access-token")
    assert provider() == "new-opaque-access-token"


@pytest.mark.parametrize(
    ("header", "claims"),
    [
        ({"typ": "Refresh"}, {"exp": 9_999_999_999}),
        ({"alg": "none"}, {"typ": "Refresh", "exp": 9_999_999_999}),
    ],
)
def test_static_provider_refuses_decodable_refresh_token(tmp_path, header, claims):
    marker = "MARKER-REFRESH-SECRET"
    path = tmp_path / "token"
    path.write_text(_jwt(header, claims, marker=marker))
    provider = StaticAccessTokenProvider(path)
    with pytest.raises(RefreshTokenRejectedError) as caught:
        provider()
    assert marker not in str(caught.value)
    assert marker not in repr(provider)


def test_static_provider_can_read_named_environment_variable(monkeypatch):
    monkeypatch.setenv("WB_TEST_ACCESS_TOKEN", "opaque-access")
    provider = StaticAccessTokenProvider(env_var="WB_TEST_ACCESS_TOKEN")
    assert provider() == "opaque-access"
