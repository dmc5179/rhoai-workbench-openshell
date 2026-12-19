# OpenShell Python SDK notes

## Scope and provenance

These are source-read findings from the pinned upstream tags, not live-gateway
measurements. RHOAI 3.6 GA reports OpenShell v0.1.3 plus 187 Red Hat commits
that are not present in this clone, so every compatibility conclusion here is
provisional until checked against that build. Upstream itself recommends using
an SDK and gateway from the same release (v0.1.3:docs/sdk/python.mdx:11).

The baseline is v0.1.3. Differences in v0.1.7 and v0.1.11 are called out
separately. `[upstream]` means directly supported by the cited upstream source;
`[inferred]` means a workbench consequence derived from it.

## Install and packaging

- [upstream] Install distribution/import package `openshell`; it contains the
  SDK but not the CLI (v0.1.3:docs/sdk/python.mdx:16,
  v0.1.3:docs/sdk/python.mdx:24). The version is dynamic and derived by
  setuptools-scm from the release tag (v0.1.3:pyproject.toml:4,
  v0.1.3:pyproject.toml:9). Thus the pinned package versions are 0.1.3, 0.1.7,
  and 0.1.11 respectively.
- [upstream] Python >=3.11 is required; classifiers cover 3.11 through 3.14
  (v0.1.3:pyproject.toml:15, v0.1.3:pyproject.toml:28).
- [upstream] Runtime dependencies are `cloudpickle>=3.0`, `grpcio>=1.60`,
  `googleapis-common-protos>=1.63`, `httpx>=0.27`, and `protobuf>=4.25`
  (v0.1.3:pyproject.toml:16). The source package contains no C/C++/Rust
  extension; its build requirements are setuptools and setuptools-scm
  (v0.1.3:pyproject.toml:4). `grpcio` is the native/compiled runtime dependency;
  no additional OS package is declared.
- [upstream] The docs say `uv add openshell`, and the repository links the
  `openshell` PyPI project (v0.1.3:docs/sdk/python.mdx:18,
  v0.1.3:README.md:12). At v0.1.3 the release workflow visibly builds a wheel
  artifact but contains no explicit PyPI publishing job
  (v0.1.3:.github/workflows/release-tag.yml:335,
  v0.1.3:.github/workflows/release-tag.yml:361). At v0.1.7 an explicit workflow
  checks PyPI then triggers wheel publication
  (v0.1.7:.github/workflows/wheel-publish.yml:103,
  v0.1.7:.github/workflows/wheel-publish.yml:108). At v0.1.11 that workflow is
  absent, although the docs and PyPI link remain. Therefore the repository
  asserts PyPI availability, but these files alone do not prove that every
  pinned version was successfully published.
- [upstream] Transport is synchronous gRPC; TLS is selected by `TlsConfig` and
  `grpc.secure_channel` (v0.1.3:python/openshell/sandbox.py:627,
  v0.1.3:python/openshell/sandbox.py:686). OAuth discovery/refresh and client
  credentials use `httpx`.

## Connection, TLS, and authentication

### Connection state and TLS

- [upstream] `SandboxClient.from_active_cluster()` resolves an explicit
  `cluster`, then `OPENSHELL_GATEWAY`, then the CLI active-gateway file. It reads
  `metadata.json` below the XDG OpenShell gateway directory
  (v0.1.3:python/openshell/sandbox.py:704,
  v0.1.3:python/openshell/sandbox.py:717,
  v0.1.3:python/openshell/sandbox.py:747).
- [upstream] An HTTPS gateway uses, in priority order, full mTLS material,
  CA-only trust, or system roots. Explicit construction accepts `endpoint`,
  `TlsConfig(ca_path, cert_path, key_path)`, and optional bearer auth
  (v0.1.3:python/openshell/sandbox.py:630,
  v0.1.3:python/openshell/sandbox.py:761). `cert_path` and `key_path` must be
  supplied together; `ca_path` alone is a supported custom CA bundle
  (v0.1.3:python/openshell/sandbox.py:140).
- [upstream] TLS client certificates are optional. User/service OIDC is a
  bearer header added per RPC, while full mTLS can be combined with a bearer
  (v0.1.3:python/openshell/sandbox.py:162,
  v0.1.3:python/openshell/sandbox.py:643). Plaintext is possible, but renewable
  client credentials are rejected on non-loopback plaintext endpoints
  (v0.1.3:python/openshell/sandbox.py:663).

### Auth options and Keycloak client shape

- [upstream] **CLI-state OIDC:** `from_active_cluster()` consumes the CLI's
  access/refresh-token state. This needs the CLI's public Authorization Code +
  PKCE client. The platform configuration makes that client public, enables
  standard flow/PKCE S256, and disables direct and device grants
  (`platform@a77a184:keycloak/realm-import.yaml:109`,
  `platform@a77a184:keycloak/realm-import.yaml:120`). The SDK itself does not
  implement interactive PKCE; login happens in the CLI first
  (v0.1.3:docs/sdk/python.mdx:28).
- [upstream] **Refresh:** default `auto_refresh=True` lazily refreshes near
  expiry; default `write_back=True` atomically persists a rotated bundle for
  other processes (v0.1.3:python/openshell/sandbox.py:710,
  v0.1.3:python/openshell/sandbox.py:721). Refresh is lock-coordinated within a
  process, re-reads disk before refreshing, and retries once after a detected
  cross-process rotation race (v0.1.3:python/openshell/sandbox.py:1996,
  v0.1.3:python/openshell/sandbox.py:2126). `auto_refresh=False` re-reads the
  access token per RPC and fails closed near expiry
  (v0.1.3:python/openshell/sandbox.py:1947).
- [upstream] **Client credentials:** `ClientCredentialsAuth` takes issuer,
  client ID, secret (string or callable), scopes, and audience. It performs
  discovery/exchange lazily, caches only in memory, and renews within 30 seconds
  of expiry with a process lock (v0.1.3:python/openshell/sandbox.py:280,
  v0.1.3:python/openshell/sandbox.py:288,
  v0.1.3:python/openshell/sandbox.py:345). It needs a separate confidential
  Keycloak client with service accounts/client-credentials enabled and an
  audience mapper. [inferred] The supplied platform files do not define this
  client; its current three clients are audience-only, dashboard, and public CLI
  (`platform@a77a184:keycloak/realm-import.yaml:67`).
- [upstream] **Static or callback bearer:** explicit `bearer_token` accepts a
  string or zero-argument callable invoked per RPC. A string never refreshes; a
  callable can provide externally refreshed tokens
  (v0.1.3:python/openshell/sandbox.py:635,
  v0.1.3:python/openshell/sandbox.py:168). It can use any Keycloak client/flow
  that produces a gateway-valid audience and claims; lifecycle and storage are
  the caller's responsibility.
- [upstream] **Device flow:** there is no Python device-flow auth class. A CLI
  device login could create the same CLI-state token bundle, but Keycloak must
  enable Device Authorization Grant on the public CLI client. The platform
  guide documents that option while deliberately leaving it disabled for
  phishing risk (`platform@a77a184:installer/keycloak-dev-guide.md:320`,
  `platform@a77a184:installer/keycloak-dev-guide.md:326`).
- [upstream] **mTLS:** `TlsConfig` can supply a client certificate/key as
  transport identity with or without bearer auth
  (v0.1.3:python/openshell/sandbox.py:143). v0.1.7 adds operator-only provider
  credential export and explicitly requires a trusted `OU=operator` mTLS cert,
  with no bearer/OIDC (v0.1.7:docs/sdk/python.mdx:71).
- [upstream] Token state is under
  `${XDG_CONFIG_HOME:-~/.config}/openshell/gateways/<gateway>/oidc_token.json`;
  selected-gateway state is `active_gateway` in the OpenShell config directory
  (v0.1.3:python/openshell/sandbox.py:718,
  v0.1.3:python/openshell/sandbox.py:1858,
  v0.1.3:python/openshell/sandbox.py:1905). Client-credential secrets and tokens
  remain only in memory.

## Sandbox API at v0.1.3

- [upstream] `create()` takes explicit workspace plus optional protobuf `spec`,
  name, labels, and exposed services. `create_from_template()` adds a workload
  template name (v0.1.3:python/openshell/sandbox.py:833,
  v0.1.3:python/openshell/sandbox.py:858). Image is not a top-level argument:
  set `spec.template`; policy and provider names are fields of `SandboxSpec`
  (v0.1.3:proto/openshell.proto:1021). An omitted spec sends an empty spec so
  image policy can come from the image/gateway defaults
  (v0.1.3:python/openshell/sandbox.py:1805).
- [upstream] `wait_ready()` polls once per second for ready/completed, fails on
  stopped/error, and defaults to 300 seconds
  (v0.1.3:python/openshell/sandbox.py:1111,
  v0.1.3:python/openshell/sandbox.py:1142).
- [upstream] `exec_stream()` accepts argv (no empty command), workspace,
  working directory, environment, byte stdin, execution timeout, and login-shell
  control. It yields byte `ExecChunk`s and a final `ExecResult`; absence of an
  exit event is an error (v0.1.3:python/openshell/sandbox.py:1162,
  v0.1.3:python/openshell/sandbox.py:1199). `exec()` optionally mirrors chunks
  to notebook process stdout/stderr and returns UTF-8-decoded stdout, stderr,
  and exit code (v0.1.3:python/openshell/sandbox.py:1221). `exec_python()` uses
  cloudpickle/base64 to send a callable and arguments
  (v0.1.3:python/openshell/sandbox.py:1258).
- [upstream] `create_session()` and `get_session()` retain sandbox/workspace for
  repeated exec, Python exec, stop/start, and delete calls
  (v0.1.3:python/openshell/sandbox.py:557,
  v0.1.3:python/openshell/sandbox.py:887,
  v0.1.3:python/openshell/sandbox.py:942).
- [upstream] `list()` is a lazy, single-pass pager with workspace, page size,
  page token and label selector; `list_all()` consumes it. Cross-workspace and
  ID-only variants also exist (v0.1.3:python/openshell/sandbox.py:945,
  v0.1.3:python/openshell/sandbox.py:985).
- [upstream] `delete()` supports `allow_missing` and returns a deletion result;
  `wait_deleted()` can guard against name reuse using the expected sandbox ID
  (v0.1.3:python/openshell/sandbox.py:1052,
  v0.1.3:python/openshell/sandbox.py:1087).
- [upstream] There is no high-level Python upload/download method in the
  `openshell` package at any of the three tags. For v0.1.3, byte stdin and
  stdout/stderr are the only direct payload path exposed by `SandboxClient`.
  [inferred] Larger files need an exec-based encoding/streaming convention or
  external/shared storage.

## Policy and providers

- [upstream] A caller can set both policy and attached provider names at create
  time by constructing the generated protobuf `SandboxSpec`; the convenience
  method does not expose dedicated `policy=` or `providers=` keywords
  (v0.1.3:proto/openshell.proto:1028,
  v0.1.3:python/openshell/sandbox.py:837). The high-level Python client has no
  attach/detach or policy-update helper at these tags, even though generated
  protobuf stubs expose gateway RPCs. [inferred] Prefer templates administered
  outside the workbench or deliberately wrap the generated API rather than
  treating raw protobufs as a stable convenience API.
- [upstream] v0.1.7 adds `client.providers().get_credentials()` for exporting
  selected runtime credentials over operator mTLS; it does not create or attach
  providers and does not retry/cache exports (v0.1.7:docs/sdk/python.mdx:90,
  v0.1.7:docs/sdk/python.mdx:99). This is a separate, high-risk operator path,
  not needed for ordinary sandbox provider attachment.

## Errors, retries, and notebook concurrency

- [upstream] Gateway RPC failures become `GatewayError`, still a
  `grpc.RpcError`, with decoded field violations, error info, and advisory retry
  delay. The SDK does not automatically retry mutations merely because retry
  guidance exists (v0.1.3:python/openshell/errors.py:32,
  v0.1.3:python/openshell/errors.py:85).
- [upstream] v0.1.3 wait methods poll, but ordinary RPCs and exec do not have a
  general retry policy. OIDC refresh has the one rotation-race retry described
  above. v0.1.7 adds one narrowly scoped retry when replica-routed exec initially
  reaches an unavailable owner (v0.1.7:python/openshell/sandbox.py:138,
  v0.1.7:python/openshell/sandbox.py:1381).
- [upstream] `SandboxClient` and `ProviderClient` are synchronous. v0.1.7 adds
  generated bindings compatible with `grpc.aio.Channel`, but applications must
  configure TLS/auth/deadlines and close the channel themselves; those stubs do
  not inherit `SandboxClient` auth (v0.1.7:docs/sdk/python.mdx:151,
  v0.1.7:docs/sdk/python.mdx:180).
- [inferred] Calling the synchronous convenience client directly in an async
  Jupyter kernel blocks its event-loop thread. Use a worker thread for the
  convenience API, or build an async wrapper around generated stubs. Auth
  refresh/client credentials use `threading.Lock`, so shared synchronous
  clients coordinate token renewal, but no broad client thread-safety contract
  is documented.

## Later-version differences

### v0.1.7

- Adds sandbox suspend/resume and wait-suspended support
  (v0.1.7:python/openshell/sandbox.py:696).
- Adds owner-replica discovery/cache and a single unrouted exec retry, important
  behind a replicated Kubernetes gateway
  (v0.1.7:python/openshell/sandbox.py:106,
  v0.1.7:python/openshell/sandbox.py:1381).
- Adds operator-mTLS provider credential retrieval and typed generated async
  bindings; the normal high-level clients remain synchronous
  (v0.1.7:docs/sdk/python.mdx:71, v0.1.7:docs/sdk/python.mdx:151).
- Runtime dependency names and Python >=3.11 floor are unchanged
  (v0.1.7:pyproject.toml:15, v0.1.7:pyproject.toml:16).

### v0.1.11

- Adds per-delete `timeout_seconds` and high-level `delete_timeout_seconds`, to
  avoid the default 30-second client deadline when Kubernetes deletion waits
  for workload termination (v0.1.11:python/openshell/sandbox.py:1147,
  v0.1.11:python/openshell/sandbox.py:1769,
  v0.1.11:docs/sdk/python.mdx:151).
- Otherwise the examined install/auth/core sandbox convenience API is materially
  the same as v0.1.7; package requirements remain Python >=3.11 and the same five
  runtime dependencies (v0.1.11:pyproject.toml:15,
  v0.1.11:pyproject.toml:16).

## Workbench pod requirements

- [inferred] Bake the exact `openshell==0.1.3` wheel and its five dependencies
  into the disconnected workbench image; do not rely on runtime PyPI access.
- [inferred] For CLI-state auth, persist/mount the OpenShell XDG gateway tree,
  including `active_gateway`, gateway `metadata.json`, `oidc_token.json`, and
  optional `mtls/ca.crt`, `tls.crt`, `tls.key`. Set `XDG_CONFIG_HOME` if mounted
  anywhere other than the workbench user's default config directory. Protect
  token files as credentials and ensure the notebook UID can update the token
  bundle when write-back is enabled.
- [inferred] For service auth, inject the client secret from a Kubernetes Secret
  (the example convention is `OPENSHELL_OIDC_CLIENT_SECRET`) and provide issuer,
  client ID, audience and optional scopes in code/config
  (v0.1.3:docs/sdk/python.mdx:52). Do not put these in the image or notebook.
- [inferred] Permit DNS/TCP egress from the workbench to the gateway Route's
  gRPC/TLS endpoint. OIDC refresh/client credentials also need egress to the
  issuer's discovery and token endpoints. If the Route uses a private CA, mount
  it and pass `TlsConfig(ca_path=...)`; the gRPC CA setting does not configure
  `httpx` trust for the issuer. Avoid `insecure=True` outside throwaway labs.

## Gaps and risks for a workbench external agent

- [inferred] The Red Hat build differs by 187 commits; API/wire compatibility,
  wheel availability, and fixes must be verified against the shipped source or
  image before P3/P4.
- [inferred] No first-class upload/download means result movement needs a
  bounded exec protocol or external storage; unbounded stdout collection can
  consume workbench memory because `exec_stream()` accumulates all chunks before
  yielding the final result (v0.1.3:python/openshell/sandbox.py:1195).
- [inferred] CLI-state auth writes rotating refresh credentials on the
  workbench PVC. Shared homes or multiple kernels create a credential ownership
  and revocation boundary; client credentials avoid disk token state but grant a
  project-level service identity. This requires the P2 threat model.
- [inferred] Custom CA trust is split: gRPC supports a CA path, while OAuth
  `httpx` only exposes normal verification or fully insecure mode at v0.1.3.
  A private issuer CA therefore needs system trust injection, not merely
  `TlsConfig.ca_path` (v0.1.3:python/openshell/sandbox.py:2034).
- [inferred] Calls are synchronous and most operations are not retried. The
  wrapper should set explicit bounded deadlines, run blocking calls away from
  the notebook event loop, make cleanup idempotent, and treat create/exec retry
  ambiguity carefully.
- [inferred] Allowing arbitrary protobuf policy/provider fields from notebook
  code can weaken the intended sandbox boundary. Workbench helpers should expose
  approved templates/policies and minimal provider names, not unrestricted raw
  specs, unless the gateway independently enforces admission.
- [inferred] v0.1.7/v0.1.11 features cannot be assumed against the RHOAI 3.6
  v0.1.3 gateway. In particular, do not depend on replica-aware exec retry,
  provider credential export, suspend/resume, async typing improvements, or
  configurable delete deadlines without compatibility tests.
