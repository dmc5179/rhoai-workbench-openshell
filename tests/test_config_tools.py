from __future__ import annotations

from wb_openshell import SandboxSpec
from wb_openshell.auth import StaticAccessTokenProvider
from wb_openshell.config import from_env
from wb_openshell.tools import run_python


def test_from_env_static_contract(tmp_path):
    token = tmp_path / "access"
    token.write_text("opaque-access")
    runner = from_env(
        {
            "OPENSHELL_ENDPOINT": "https://gateway.example.test:443",
            "OPENSHELL_WORKSPACE": "project-a",
            "OPENSHELL_AUTH_MODE": "static",
            "OPENSHELL_STATIC_TOKEN_FILE": str(token),
            "OPENSHELL_GATEWAY_CA": "/etc/pki/custom.pem",
            "OPENSHELL_GATEWAY_CONNECT_ADDRESS": "router-internal-default.openshift-ingress.svc:443",
            "OPENSHELL_ALLOWED_TEMPLATES": "python-safe, data-readonly",
        },
        template="python-safe",
        sdk_client_factory=lambda *_args, **_kwargs: None,
    )
    assert isinstance(runner.token_provider, StaticAccessTokenProvider)
    assert runner.token_provider() == "opaque-access"
    assert runner.allowed_templates == {"python-safe", "data-readonly"}
    assert runner.connect_address == "router-internal-default.openshift-ingress.svc:443"


def test_from_env_passes_spec(tmp_path):
    token = tmp_path / "access"
    token.write_text("opaque-access")
    spec = SandboxSpec(providers=["maas"], environment={"OPENAI_BASE_URL": "https://maas.example.test/v1"})
    runner = from_env(
        {
            "OPENSHELL_ENDPOINT": "https://gateway.example.test:443",
            "OPENSHELL_WORKSPACE": "project-a",
            "OPENSHELL_AUTH_MODE": "static",
            "OPENSHELL_STATIC_TOKEN_FILE": str(token),
        },
        spec=spec,
        sdk_client_factory=lambda *_args, **_kwargs: None,
    )
    assert runner.spec is spec


def test_run_python_delegates_code():
    class FakeRunner:
        def run(self, *, code):
            return f"ran:{code}"

    assert run_python("print(1)", runner=FakeRunner()) == "ran:print(1)"
