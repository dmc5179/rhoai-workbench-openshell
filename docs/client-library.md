# Workbench OpenShell client library

Status: implemented and unit-tested for P3. These are source-read and fake-client results, not live gateway,
Keycloak, or cluster results.

## API

`wb_openshell.SandboxRunner` is a synchronous, bounded wrapper around the OpenShell 0.1.3 Python SDK. It accepts
only a TLS endpoint (`https://` or `grpcs://`), a workspace, a callable token provider, and an optional
gateway-administered workload template. If a template is selected, it must occur in `allowed_templates`; the
wrapper exposes no raw `SandboxSpec`, policy, provider, or image input.

Use `with runner.session():` to create and reuse one sandbox. The name combines a sanitized `NB_PREFIX` (or pod
hostname) with a short random suffix. The outermost context deletes it with `allow_missing=True`; `keep=True`
retains it until `runner.cleanup()` or `runner.close()`. Creation, readiness, command execution, and deletion all
have finite SDK deadlines. Errors derive from `WbOpenShellError`; deadline failures are
`SandboxTimeoutError`.

`runner.run(argv=[...], stdin=...)` executes an argument vector without a shell. `runner.run(code=...)` sends the
code as byte stdin to `python3 -`, avoiding shell quoting. The combined retained stdout and stderr is limited by
`max_output_bytes`; `RunResult.truncated` reports clipping. OpenShell 0.1.3 itself accumulates the complete gRPC
stream before returning, so this wrapper bounds retained results but cannot prevent transient SDK memory use.
Large data should use external/shared storage rather than stdout.

`wb_openshell.run_python(code, runner=None)` is the plain helper. `wb_openshell.tools.langchain_tool(runner)`
returns a `StructuredTool` when `langchain-core` is installed and otherwise raises a dependency-specific import
error. Neither LangChain nor MLflow is a package dependency.

When `MLFLOW_TRACKING_URI` is set and MLflow is importable, each run creates an
`openshell.sandbox.run` span. Attributes include sandbox, workspace, exit code, duration, truncation, byte
lengths, and SHA-256 hashes. Code/stdin, stdout, stderr, assertions, and access tokens are never attributes.
`WB_USER_SELF_REPORTED`, when set, becomes `wb.user.self_reported`; it is explicitly self-reported workbench
metadata and is not an authenticated user identity.

## Environment contract for P5

`from_env()` reads:

| Variable | Required | Meaning |
|---|---:|---|
| `OPENSHELL_ENDPOINT` | yes | TLS gateway origin, for example `https://gateway.example:443` |
| `OPENSHELL_WORKSPACE` | yes | Existing workspace available to this identity |
| `OPENSHELL_GATEWAY_CA` | no | CA bundle passed to SDK `TlsConfig.ca_path` |
| `OPENSHELL_AUTH_MODE` | no | `sa` (default, O2) or `static` (O3) |
| `OPENSHELL_TOKEN_URL` | O2 | Absolute HTTPS Keycloak token endpoint |
| `OPENSHELL_CLIENT_ID` | O2 | Per-project federated client ID |
| `OPENSHELL_SA_TOKEN_PATH` | O2 | Projected token; default `/var/run/secrets/openshell/token` |
| `OPENSHELL_STATIC_TOKEN_FILE` | O3 | File containing an access token only |
| `OPENSHELL_ALLOWED_TEMPLATES` | no | Comma-separated gateway template allowlist |

The O2 HTTP client uses an explicit `verify` CA path when supplied directly to
`KubernetesSATokenProvider`; otherwise it honors `SSL_CERT_FILE`, then `REQUESTS_CA_BUNDLE`, then system trust.
This matches the observed RHOAI workbench CA injection described in
`docs/research/cluster-readonly/README.md`. `OPENSHELL_GATEWAY_CA` configures gRPC trust only. The Keycloak CA
must therefore be in `SSL_CERT_FILE`/`REQUESTS_CA_BUNDLE` or system trust.

## Authentication behavior

O2 uses `KubernetesSATokenProvider`. It requires HTTPS, reads the projected Kubernetes service-account token
again for every exchange (so kubelet rotation is observed), and posts `client_credentials`, `client_id`, the JWT
bearer assertion type, and that token as `client_assertion`. The access token is cached only in memory until
`expires_in - refresh_margin`; refresh is lock-coordinated. HTTP failures report only the status, not a response
body that might contain a credential. Provider representations redact assertions and access tokens.

O3 uses `StaticAccessTokenProvider`. It re-reads its file or environment variable on every call, warns once when
a decodable JWT is expired, and rejects a decodable JWT whose header or claim identifies it as a refresh token.
Opaque credentials cannot be classified, so P5 must mount an access-token-only Secret. No refresh token is
stored or refreshed by this library.

## Threat-model boundary

The detailed model is in `docs/auth-design.md`.

- F4: this library accepts only an allowlisted gateway template and cannot submit raw provider/policy specs.
  Per-project providers, credential visibility tests, and workspace ownership remain gateway/P5/P6 controls.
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
- Readiness has `timeout_seconds` and a finite polling deadline
  (`v0.1.3:python/openshell/sandbox.py:1111-1160`).
- `exec()` accepts argv, byte stdin, `timeout_seconds`, and `no_login_shell`; it returns decoded stdout, stderr,
  and exit code (`v0.1.3:python/openshell/sandbox.py:1162-1256`).
- Idempotent deletion is available through `delete(..., allow_missing=True)`
  (`v0.1.3:python/openshell/sandbox.py:1052-1065`).

The Red Hat RHOAI build reportedly carries additional commits, so live wire/API compatibility is still a P6
check. No cluster or Keycloak was contacted during P3.
