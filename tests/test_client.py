from __future__ import annotations

import sys
from contextlib import contextmanager
from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from wb_openshell.client import (
    NetworkEndpoint,
    NetworkPolicyRule,
    SandboxRunner,
    SandboxSpec,
)
from wb_openshell.errors import (
    ConfigurationError,
    PythonRuntimeUnavailableError,
    SandboxTimeoutError,
    TemplateNotAllowedError,
)
from wb_openshell.tracing import notebook_trace


@dataclass
class FakeSandbox:
    name: str
    id: str = "sandbox-id"


class FakeSandboxClient:
    def __init__(self):
        self.created: list[tuple[str, str, str | None]] = []
        self.created_specs: list[object] = []
        self.waited: list[tuple[str, float]] = []
        self.deleted: list[tuple[str, bool]] = []
        self.exec_calls: list[dict[str, object]] = []
        self.result = SimpleNamespace(exit_code=0, stdout="ok\n", stderr="")
        self.exec_error: Exception | None = None
        self.wait_error: Exception | None = None
        self.closed = False

    def create(self, *, workspace, name, spec=None):
        self.created.append((workspace, name, None))
        self.created_specs.append(spec)
        return FakeSandbox(name)

    def create_from_template(self, *, workspace, workload_template, name, spec=None):
        self.created.append((workspace, name, workload_template))
        self.created_specs.append(spec)
        return FakeSandbox(name)

    def wait_ready(self, name, *, workspace, timeout_seconds):
        self.waited.append((workspace, timeout_seconds))
        if self.wait_error:
            raise self.wait_error
        return FakeSandbox(name)

    def delete(self, name, *, workspace, allow_missing):
        self.deleted.append((name, allow_missing))

    def exec(self, sandbox, command, **kwargs):
        self.exec_calls.append({"sandbox": sandbox, "command": command, **kwargs})
        if self.exec_error:
            raise self.exec_error
        return self.result

    def close(self):
        self.closed = True


@pytest.fixture
def fake_client():
    return FakeSandboxClient()


@pytest.fixture
def runner(fake_client, monkeypatch):
    monkeypatch.setenv("NB_PREFIX", "My_Notebook")

    def factory(*_args, **_kwargs):
        return fake_client

    return SandboxRunner(
        "https://gateway.example.test:443",
        "project-a",
        lambda: "MARKER-TOKEN-SECRET",
        default_timeout=7,
        sdk_client_factory=factory,
    )


def test_session_create_reuse_and_idempotent_delete(runner, fake_client):
    with runner.session() as first:
        assert first.name.startswith("my-notebook-")
        with runner.session() as second:
            assert second.name == first.name
    assert len(fake_client.created) == 1
    assert fake_client.waited == [("project-a", 7.0)]
    assert fake_client.deleted == [(first.name, True)]
    runner.cleanup()
    assert len(fake_client.deleted) == 1


def test_notebook_trace_has_create_exec_delete_children(runner, monkeypatch):
    spans = []
    active = []

    class Span:
        def __init__(self, name):
            self.name = name
            self.parent = active[-1].name if active else None
            self.attributes = {}

        def set_attributes(self, attributes):
            self.attributes.update(attributes)

    @contextmanager
    def start_span(*, name):
        span = Span(name)
        spans.append(span)
        active.append(span)
        try:
            yield span
        finally:
            active.pop()

    monkeypatch.setenv("MLFLOW_TRACKING_URI", "https://mlflow.example.test")
    monkeypatch.setitem(sys.modules, "mlflow", SimpleNamespace(start_span=start_span))
    with notebook_trace():
        result = runner.run(["true"])

    assert result.exit_code == 0
    assert [span.name for span in spans] == [
        "openshell.notebook.cell",
        "openshell.sandbox.create",
        "openshell.sandbox.exec",
        "openshell.sandbox.delete",
    ]
    for span in spans[1:]:
        assert span.parent == "openshell.notebook.cell"
        assert span.attributes["sandbox.name"] == result.sandbox
        assert span.attributes["sandbox.template"] == "default"
        assert span.attributes["exit_code"] == 0
        assert span.attributes["duration_s"] >= 0
        assert span.attributes["truncated"] is False


def test_keep_preserves_until_explicit_cleanup(runner, fake_client):
    with runner.session(keep=True) as sandbox:
        kept_name = sandbox.name
    assert fake_client.deleted == []
    runner.cleanup()
    assert fake_client.deleted == [(kept_name, True)]


def test_code_uses_python_stdin_and_reuses_explicit_session(runner, fake_client):
    with runner.session():
        first = runner.run(code="print('first')")
        positional = runner.run("print('positional')")
        second = runner.run(["printf", "second"], stdin="input", timeout=2.2)
        assert first.sandbox == second.sandbox
    assert len(fake_client.created) == 1
    assert fake_client.exec_calls[0]["command"] == ["python3", "-"]
    assert fake_client.exec_calls[0]["stdin"] == b"print('first')"
    assert fake_client.exec_calls[0]["timeout_seconds"] == 7
    assert fake_client.exec_calls[0]["no_login_shell"] is True
    assert positional.stdout == "ok\n"
    assert fake_client.exec_calls[1]["command"] == ["python3", "-"]
    assert fake_client.exec_calls[1]["stdin"] == b"print('positional')"
    assert fake_client.exec_calls[2]["stdin"] == b"input"
    assert fake_client.exec_calls[2]["timeout_seconds"] == 3


def test_output_is_bounded_across_stdout_and_stderr(fake_client):
    fake_client.result = SimpleNamespace(exit_code=3, stdout="123456", stderr="abcdef")
    runner = SandboxRunner(
        "grpcs://gateway.example.test:443",
        "project-a",
        lambda: "token",
        max_output_bytes=8,
        sdk_client_factory=lambda *_args, **_kwargs: fake_client,
    )
    result = runner.run(["command"])
    assert result.exit_code == 3
    assert result.stdout == "123456"
    assert result.stderr == "ab"
    assert result.truncated is True
    assert len(result.stdout.encode()) + len(result.stderr.encode()) <= 8


def test_exec_timeout_becomes_typed_and_does_not_leak_token(
    runner, fake_client, caplog
):
    fake_client.exec_error = TimeoutError("MARKER-TOKEN-SECRET")
    with pytest.raises(SandboxTimeoutError) as caught:
        runner.run(["slow-command"])
    rendered = f"{caught.value!s} {caught.value!r} {runner!r} {caplog.text}"
    assert "MARKER-TOKEN-SECRET" not in rendered
    assert len(fake_client.deleted) == 1


def test_readiness_timeout_is_typed_and_partial_sandbox_is_deleted(runner, fake_client):
    fake_client.wait_error = TimeoutError("deadline")
    with pytest.raises(SandboxTimeoutError, match="ready"), runner.session():
        pass
    assert len(fake_client.created) == 1
    assert fake_client.deleted == [(fake_client.created[0][1], True)]


def test_template_allowlist_is_enforced_before_client_creation(fake_client):
    with pytest.raises(TemplateNotAllowedError):
        SandboxRunner(
            "https://gateway.example.test",
            "project-a",
            lambda: "token",
            template="unapproved",
            allowed_templates=("approved",),
            sdk_client_factory=lambda *_args, **_kwargs: fake_client,
        )
    approved = SandboxRunner(
        "https://gateway.example.test",
        "project-a",
        lambda: "token",
        template="approved",
        allowed_templates=("approved",),
        sdk_client_factory=lambda *_args, **_kwargs: fake_client,
    )
    with approved.session():
        pass
    assert fake_client.created[0][2] == "approved"


def test_validated_spec_is_translated_for_template_creation(fake_client):
    spec = SandboxSpec(
        providers=("maas",),
        environment={"OPENAI_BASE_URL": "https://maas.example.test/llm/model/v1"},
        network_policies=(
            NetworkPolicyRule(
                name="maas_api",
                endpoints=(
                    NetworkEndpoint(
                        host="maas.example.test",
                        port=443,
                        protocol="rest",
                        enforcement="enforce",
                        access="read_write",
                    ),
                ),
                binaries=("/usr/bin/curl",),
            ),
        ),
    )
    runner = SandboxRunner(
        "https://gateway.example.test",
        "project-a",
        lambda: "token",
        template="python-safe",
        allowed_templates=("python-safe",),
        spec=spec,
        sdk_client_factory=lambda *_args, **_kwargs: fake_client,
    )
    with runner.session():
        pass

    sdk_spec = fake_client.created_specs[0]
    assert list(sdk_spec.providers) == ["maas"]
    assert dict(sdk_spec.environment) == {
        "OPENAI_BASE_URL": "https://maas.example.test/llm/model/v1"
    }
    rule = sdk_spec.policy.network_policies["maas_api"]
    assert rule.name == "maas_api"
    assert rule.endpoints[0].host == "maas.example.test"
    assert rule.endpoints[0].port == 443
    assert rule.endpoints[0].protocol == "rest"
    assert rule.endpoints[0].enforcement == 1
    assert rule.endpoints[0].access == 2
    assert rule.binaries[0].path == "/usr/bin/curl"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("host", "https://maas.example.test/path"),
        ("host", "*.example.test"),
        ("host", "169.254.169.254"),
        ("host", "169.254.1.1"),
        ("host", "fe80::1"),
        ("host", "127.0.0.1"),
        ("host", "::1"),
        ("host", "0.0.0.0"),
        ("host", "::"),
        ("port", 0),
        ("port", 65536),
        ("binary", "usr/bin/curl"),
        ("binary", "/a/../bin/sh"),
    ],
)
def test_network_spec_rejects_unbounded_values(field, value):
    endpoint_args = {
        "host": "maas.example.test",
        "port": 443,
        "protocol": "rest",
        "access": "read_only",
    }
    binaries = ("/usr/bin/curl",)
    if field == "binary":
        binaries = (value,)
    else:
        endpoint_args[field] = value
    with pytest.raises(ConfigurationError):
        NetworkPolicyRule(
            name="maas_api",
            endpoints=(NetworkEndpoint(**endpoint_args),),
            binaries=binaries,
        )


def test_rest_endpoint_requires_access_preset():
    with pytest.raises(ConfigurationError, match="requires an access preset"):
        NetworkEndpoint(host="maas.example.test", port=443, protocol="rest")


def test_code_run_reports_missing_python_runtime(runner, fake_client):
    fake_client.result = SimpleNamespace(
        exit_code=127,
        stdout="",
        stderr="sh: python3: command not found\n",
    )
    with pytest.raises(PythonRuntimeUnavailableError, match="workload template with Python"):
        runner.run(code="print(45)")
    assert len(fake_client.deleted) == 1


def test_routed_sdk_adapter_sets_connect_target_and_public_authority(monkeypatch):
    import openshell.sandbox as sdk
    from wb_openshell import _sdk_adapter

    calls: dict[str, object] = {}

    class FakeGrpc:
        @staticmethod
        def ssl_channel_credentials(**kwargs):
            calls["credentials"] = kwargs
            return "credentials"

        @staticmethod
        def secure_channel(target, credentials, options):
            calls["secure_channel"] = (target, credentials, options)
            return "channel"

        @staticmethod
        def intercept_channel(channel, _interceptor):
            return channel

    monkeypatch.setattr(_sdk_adapter, "version", lambda _name: "0.1.3")
    monkeypatch.setattr(sdk, "grpc", FakeGrpc)
    monkeypatch.setattr(sdk, "_normalize_bearer", lambda _token: None)
    monkeypatch.setattr(sdk, "_error_mapping_channel", lambda channel: channel)
    monkeypatch.setattr(
        sdk,
        "openshell_pb2_grpc",
        SimpleNamespace(OpenShellStub=lambda channel: ("stub", channel)),
    )
    client = _sdk_adapter.create_routed_sandbox_client(
        authority="gateway.example.test:443",
        connect_address="router-internal-default.openshift-ingress.svc:443",
        tls=SimpleNamespace(ca_path=None, key_path=None, cert_path=None),
        bearer_token=None,
        timeout=7,
    )

    assert calls["secure_channel"] == (
        "router-internal-default.openshift-ingress.svc:443",
        "credentials",
        (
            ("grpc.ssl_target_name_override", "gateway.example.test"),
            ("grpc.default_authority", "gateway.example.test"),
        ),
    )
    assert client._endpoint == "gateway.example.test:443"
    assert client._timeout == 7
    assert calls["credentials"] == {
        "root_certificates": None,
        "private_key": None,
        "certificate_chain": None,
    }


@pytest.mark.parametrize(
    "endpoint",
    ["http://gateway.example.test", "gateway.example.test:443", "https://gateway/x"],
)
def test_non_tls_or_non_origin_endpoint_is_rejected(endpoint):
    with pytest.raises(ConfigurationError):
        SandboxRunner(endpoint, "project-a", lambda: "token")


def test_run_validates_exactly_one_payload(runner):
    with pytest.raises(ConfigurationError):
        runner.run()
    with pytest.raises(ConfigurationError):
        runner.run(["true"], code="pass")


def test_generated_sandbox_name_fits_openshell_limit(monkeypatch):
    from wb_openshell import client as client_module

    monkeypatch.setenv("NB_PREFIX", "/notebook/wb-test-proj/openshell-workbench")
    name = f"{client_module._name_prefix()}-{'a' * 6}"
    assert len(name) <= 19
