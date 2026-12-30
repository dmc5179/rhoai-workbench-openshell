# Workbench OpenShell client library

Status: P3 is live-tested; the P13-P15 additions below are implemented and unit-tested locally but still need
their planned live gateway and cluster checks.

## API

`wb_openshell.SandboxRunner` is a synchronous, bounded wrapper around the OpenShell 0.1.3 Python SDK. It accepts
only a TLS endpoint (`https://` or `grpcs://`), a workspace, a callable token provider, and an optional
gateway-administered workload template. If a template is selected, it must occur in `allowed_templates`.

P13 adds the narrow `wb_openshell.SandboxSpec`, `NetworkPolicyRule`, and `NetworkEndpoint` models. They expose
provider names, environment strings, and named network rules with endpoints, enforcement, access presets, and
absolute binary paths. They validate those fields before importing the SDK and translate them to the generated
0.1.3 protobuf at sandbox creation. Raw dictionaries, protobufs, L7 rules, filesystem/process policy, arbitrary
images, and other policy fields remain unavailable. A `rest` endpoint must set `access` because the gateway
rejects an L7 endpoint that has neither an access preset nor L7 rules (live 2026-12-23 finding 7).

```python
from wb_openshell import NetworkEndpoint, NetworkPolicyRule, SandboxRunner, SandboxSpec

spec = SandboxSpec(
    providers=("maas",),
    environment={"OPENAI_BASE_URL": "https://maas.example.test/llm/model/v1"},
    network_policies=(NetworkPolicyRule(
        name="maas_api",
        endpoints=(NetworkEndpoint(
            host="maas.example.test", port=443, protocol="rest",
            enforcement="enforce", access="read_write",
        ),),
        binaries=("/usr/bin/curl",),
    ),),
)
runner = SandboxRunner(..., spec=spec)
```

Use `with runner.session():` to create and reuse one sandbox. The name combines a sanitized `NB_PREFIX` (or pod
hostname) with a short random suffix. The outermost context deletes it with `allow_missing=True`; `keep=True`
retains it until `runner.cleanup()` or `runner.close()`. Creation, readiness, command execution, and deletion all
have finite SDK deadlines. Errors derive from `WbOpenShellError`; deadline failures are
`SandboxTimeoutError`.

`runner.run(argv=[...], stdin=...)` executes an argument vector without a shell. `runner.run(code=...)` sends the
code as byte stdin to `python3 -`, avoiding shell quoting. The combined retained stdout and stderr is limited by
`max_output_bytes`; `RunResult.truncated` reports clipping. OpenShell 0.1.3 itself accumulates the complete gRPC
stream before returning, so this wrapper bounds retained results but cannot prevent transient SDK memory use.
Large data should use external/shared storage rather than stdout. If a code run returns 127 with
`python3: command not found`, the wrapper raises `PythonRuntimeUnavailableError` with guidance to select a Python
template or use an argv command available in the default image.

The workbench may select an image only through an allowlisted, gateway-administered workload template. An
OpenShell administrator creates the template, preferably with a digest-pinned image, and publishes only its name:

```python
from pathlib import Path

from openshell import SandboxClient, TlsConfig

client = SandboxClient(
    "<gateway-host>:443",
    tls=TlsConfig(ca_path=Path("<ca-path>")),  # must be a Path in openshell 0.1.3
    bearer_token=token_provider,
)
client.sandbox_templates().create(
    workspace="<workspace>",
    name="python-safe",
    image="<python-sandbox-image>@sha256:<digest>",
)
```

**Image requirement (live 2026-12-28):** `python3` on the sandbox `PATH` must be usable under the default
sandbox filesystem policy, which allows reads of `/usr`, `/lib`, `/etc` and similar but not `/opt`.
`registry.access.redhat.com/ubi9/python-312` fails (`init_import_site ... PermissionError`) because its
`python3` is a venv under `/opt/app-root`; `registry.access.redhat.com/ubi9/ubi` works (system
`/usr/bin/python3`, Python 3.9). A Python 3.12 template needs a non-venv image or a policy that reads
`/opt/app-root`.

`SandboxTemplateClient.create(..., image=...)` is present in the pinned SDK
(`v0.1.3:python/openshell/sandbox.py:1288-1345`). Add `python-safe` to `OPENSHELL_ALLOWED_TEMPLATES`, then call
`from_env(template="python-safe")`. Template administration and image approval remain outside this library.

`wb_openshell.run_python(code, runner=None)` is the plain helper. `wb_openshell.tools.langchain_tool(runner)`
returns a `StructuredTool` when `langchain-core` is installed and otherwise raises a dependency-specific import
error. Neither LangChain nor MLflow is a core package dependency. See the
[LangGraph workbench example](langgraph-example.md) for an agent loop that calls MaaS from the workbench and
runs generated Python through this tool in an OpenShell sandbox.

When `MLFLOW_TRACKING_URI` is set and MLflow is importable, wrap one cell in
`wb_openshell.notebook_trace()`. The runner creates child spans for create/readiness, exec, and delete.
Attributes are limited to sandbox name, selected template, lifecycle step, exit code, duration, and truncation.
Commands, code/stdin, stdout, stderr, tokens, credentials, and environment values are never attributes. Without
MLflow or the tracking URI, all tracing contexts are no-ops. See `docs/mlflow-tracing.md`.

## Environment contract for P5

`from_env()` reads:

| Variable | Required | Meaning |
|---|---:|---|
| `OPENSHELL_ENDPOINT` | yes | TLS gateway origin, for example `https://gateway.example:443` |
| `OPENSHELL_WORKSPACE` | yes | Existing workspace available to this identity |
| `OPENSHELL_GATEWAY_CONNECT_ADDRESS` | no | Internal TCP target for both gRPC and O2 token HTTPS; public URL hosts remain TLS SNI/authority |
| `OPENSHELL_GATEWAY_CA` | no | CA bundle passed to SDK `TlsConfig.ca_path` |
| `OPENSHELL_AUTH_MODE` | no | `sa` (default, O2) or `static` (O3) |
| `OPENSHELL_TOKEN_URL` | O2 | Absolute HTTPS Keycloak token endpoint |
| `OPENSHELL_CLIENT_ID` | O2 | Per-project federated client ID |
| `OPENSHELL_SA_TOKEN_PATH` | O2 | Projected token; default `/var/run/secrets/openshell/token` |
| `OPENSHELL_STATIC_TOKEN_FILE` | O3 | File containing an access token only |
| `OPENSHELL_ALLOWED_TEMPLATES` | no | Comma-separated gateway template allowlist |
| `OPENSHELL_CODE_TEMPLATE` | notebook | Allowlisted Python workload-template name used by notebook 01 |

The O2 HTTP client uses an explicit `verify` CA path when supplied directly to
`KubernetesSATokenProvider`; otherwise it honors `SSL_CERT_FILE`, then `REQUESTS_CA_BUNDLE`, then system trust.
This matches the observed RHOAI workbench CA injection described in
`docs/research/cluster-readonly/README.md`. `OPENSHELL_GATEWAY_CA` configures gRPC trust only. The Keycloak CA
must therefore be in `SSL_CERT_FILE`/`REQUESTS_CA_BUNDLE` or system trust.

When `OPENSHELL_GATEWAY_CONNECT_ADDRESS` is set, gRPC connects to that target with
`grpc.ssl_target_name_override` and `grpc.default_authority` set to the host in `OPENSHELL_ENDPOINT`. The O2
HTTP transport connects to the same target while retaining the Keycloak URL's Host header and TLS SNI. The SDK
0.1.3 constructor has no channel-options parameter (`v0.1.3:python/openshell/sandbox.py:630-699`), so the gRPC
path is a fail-closed, version-checked adapter around those private 0.1.3 channel fields. The HTTPX path uses a
custom transport and httpcore's `sni_hostname` request extension. Both paths are **UNVERIFIED live** pending P15;
unset the variable to retain the normal SDK and HTTPX connection behavior.

## Authentication behavior

O2 uses `KubernetesSATokenProvider`. It requires HTTPS, reads the projected Kubernetes service-account token
again for every exchange (so kubelet rotation is observed), and posts `client_credentials`, the JWT
bearer assertion type, and that token as `client_assertion`. The access token is cached only in memory until
`expires_in - refresh_margin`; refresh is lock-coordinated. HTTP failures report only the status, not a response
body that might contain a credential. Provider representations redact assertions and access tokens.

O3 uses `StaticAccessTokenProvider`. It re-reads its file or environment variable on every call, warns once when
a decodable JWT is expired, and rejects a decodable JWT whose header or claim identifies it as a refresh token.
Opaque credentials cannot be classified, so P5 must mount an access-token-only Secret. No refresh token is
stored or refreshed by this library.

## Threat-model boundary

The detailed model is in `docs/auth-design.md`.

- F4: this library accepts only an allowlisted gateway template and the narrow validated P13 spec. It cannot
  submit raw protobufs or unmodeled policy fields. Per-project providers, credential visibility tests, and
  workspace ownership remain gateway/live-test controls.
- F7: the library never sends the caller token as sandbox stdin, argv, output, or tracing metadata. Proving that
  gateway-minted sandbox JWTs cannot list workspaces or create sandboxes remains a P6 negative test.
- F10: TLS is mandatory here, but unique audiences per gateway and cross-gateway rejection are Keycloak/gateway
  configuration and P6 tests.
- F12: reading a projected assertion and using the JWT-bearer exchange is implemented here. Binding the client
  to the exact service-account subject, and rejecting another project's assertion, remain Keycloak/P6 work.
- F17: fresh projected-token reads are implemented here. The realm-only projected audience and proof that the
  token fails against the Kubernetes API remain P5 manifest and P6 negative-test responsibilities.

Anyone with project `edit` can still act as the workbench service account; the library does not change that O2
identity boundary.

## OpenShell 0.1.3 verification

The package installed successfully from PyPI as `openshell==0.1.3` on 2026-12-18. Source was also read at the
pinned upstream tag:

- `TlsConfig.ca_path` supports CA-only TLS, and `cert_path`/`key_path` are paired
  (`v0.1.3:python/openshell/sandbox.py:139-159`).
- `SandboxClient(endpoint, tls=..., bearer_token=..., timeout=...)` accepts a zero-argument bearer callable and
  invokes it through the auth interceptor (`v0.1.3:python/openshell/sandbox.py:162-179,627-699`).
- Template creation is `create_from_template(workspace=..., workload_template=..., name=...)`
  (`v0.1.3:python/openshell/sandbox.py:858-885`).
- Both `create()` and `create_from_template()` accept a generated protobuf `SandboxSpec`; its fields include
  environment, policy, and providers (`v0.1.3:python/openshell/sandbox.py:833-885`;
  `v0.1.3:proto/openshell.proto:1021-1032`).
- Readiness has `timeout_seconds` and a finite polling deadline
  (`v0.1.3:python/openshell/sandbox.py:1111-1160`).
- `exec()` accepts argv, byte stdin, `timeout_seconds`, and `no_login_shell`; it returns decoded stdout, stderr,
  and exit code (`v0.1.3:python/openshell/sandbox.py:1162-1256`).
- Idempotent deletion is available through `delete(..., allow_missing=True)`
  (`v0.1.3:python/openshell/sandbox.py:1052-1065`).

The Red Hat RHOAI build reportedly carries additional commits, so live wire/API compatibility is still a P6
check. No cluster or Keycloak was contacted during P3.
