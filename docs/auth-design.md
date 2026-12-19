# Auth design: how a workbench signs in to an OpenShell gateway (W1)

Status: REVIEWED DRAFT (phase P2, 2026-12-18). Adversarial review folded in; nothing here is tested live.

Labels: **[doc]** Red Hat documentation, **[upstream]** source at a pinned tag, **[repo]** the platform repo,
**[inferred]** our reasoning.

## Problem

The workbench pod needs an access token that the OpenShell gateway accepts, so the notebook can create sandboxes
and run code in them. The documented sign-in doesn't work from a pod:

- [doc] RHOAI 3.6 "Connect the OpenShell CLI to a gateway": the public CLI client uses Authorization Code with
  PKCE S256, and the user needs "a browser that can reach and trust the issuer". The callback listens on
  `127.0.0.1` at a random port ([repo] `installer/keycloak-dev-guide.md:319-332`), which a laptop browser can't
  reach inside a pod.
- [doc] Non-interactive, service and device flows aren't documented for OpenShell.

## What the gateway checks

- [upstream] v0.1.3 `crates/openshell-server/src/auth/oidc.rs:845-862`: tokens must carry `iss`, `aud`, `exp`,
  `sub`; the principal is `sub`.
- [repo] The installer contract (`docs/reference/keycloak-design.md`): audience `openshell-api-<ns>`, roles from
  `realm_access.roles`, realm roles `openshell-admin` and `openshell-user` granted through groups.
- [upstream] Workspace members are added by "OIDC subject claim identifying the principal" with role `user` or
  `admin` (v0.1.3 `crates/openshell-cli/src/main.rs:2512-2527`).
- [repo] Realm token lifetimes: access token 5 min, SSO idle 30 min, SSO max 10 h; no offline tokens for the CLI
  client (`docs/reference/keycloak-design.md:37-38`).

So any option must produce a token from the gateway's realm with the gateway audience, the `openshell-user` role,
and a `sub` that is a member of the right workspace.

## Options

| ID | Option | Identity in the gateway | Secret in the workbench | Support basis |
|---|---|---|---|---|
| O1 | Confidential client per project, client credentials with a static client secret | Client's service-account user (one per project) | Client secret (long-lived) | [upstream] SDK `ClientCredentialsAuth`; Keycloak client credentials is standard |
| O2 | Confidential client per project, **client credentials authenticated with the workbench's Kubernetes service account token** (RHBK "Signed JWT - Federated" + Kubernetes identity provider) | Client's service-account user (one per project) | None stored; projected SA token (short-lived, audience-bound) | [doc] RHBK 26.6 Server Administration Guide 9.9 "Kubernetes identity providers": feature `kubernetes-service-accounts`, "enabled by default"; release notes 9.1.2 "Federated client authentication" |
| O3 | User signs in on a laptop (CLI `--print-url` flow), then pastes a short-lived token or refresh token into a project Secret | The real user | User refresh token (up to SSO max 10 h) | [inferred]; uses only the documented CLI flow |
| O4 | Device authorization grant on a dedicated public client for workbenches | The real user | Refresh token in the pod | [doc] RHBK supports the device grant; [repo] turned off on the CLI client because "device codes on a public client can be used for phishing" (`keycloak/realm-import.yaml:109-114`) |
| O5 | JWT Authorization Grant (RFC 7523): the workbench presents its SA token as an assertion and gets a token for a Keycloak **user** mapped from the SA `sub` | A Keycloak user per SA | None stored | [doc] RHBK 26.6 release notes 9.1.1; KCS article 7143879. Supported status: confirm |
| O6 | Standard token exchange v2 from a Keycloak token the workbench already has (only if the RHOAI login uses the same realm and the token reaches the pod) | The real user | Depends | [doc] KCS 5445811: token exchange v2 "fully supported with RHBK 26.2", internal-to-internal in the same realm. [inferred] RHOAI's auth proxy probably doesn't pass a token to the kernel: verify |
| O7 | SPIFFE/SPIRE | n/a | n/a | [doc] RHOAI 3.6: supervisor-only, experimental; "Mounting the socket does not automatically expose its identity to agent code" |

## Threat model (what each option must survive)

Who can reach the workbench's credentials: anyone with `edit` on the data science project can exec into the pod,
read its env, mount its Secrets or run code as its service account. Treat **project editors as able to act as the
workbench identity**.

| Threat | O1 | O2 | O3 | O4 | O5 |
|---|---|---|---|---|---|
| Stolen long-lived secret reused from anywhere | High (static secret) | Low (projected token expires; audience-bound; rotate by kubelet) | Medium (refresh token up to 10 h) | Medium | Low |
| Project editor acts as the identity | Yes (by design) | Yes (by design) | Yes: acts as **the user** (worse) | Yes: acts as the user | Yes |
| Cross-project misuse (project A's identity reaches project B's workspace) | Prevented by per-project client and workspace membership | Same, plus Keycloak binds the client to one SA `sub` | Depends on the user's memberships | Same | Same as O2 |
| Phishing | n/a | n/a | Low (user starts the flow) | **High** (device codes) | n/a |
| Attribution in gateway logs | Project identity, not the person | Project identity | Person | Person | SA-mapped user |
| Revocation | Rotate secret or disable client | Disable client, or delete the SA | Revoke the user session | Revoke session | Disable user or IdP link |
| Keycloak admin load | One client per project | One client + IdP binding per project | None | One client | One IdP + mapping per project |

Rows added after the review (`docs/reviews/auth-design-review.md`):

| Threat | Applies to | Control |
|---|---|---|
| Token for gateway A replayed on gateway B (same realm; only `iss` and one `aud` are checked, v0.1.3 `auth/oidc.rs:840-853`) | All | Invariant: one audience per gateway, never reused; test that A's token is rejected by B (F10) |
| Client created without the "Signed JWT - Federated" SA-subject binding, so any SA token in any namespace works | O2, O5 | Mandatory negative test: another SA's assertion against the client is rejected (F12, F19) |
| Workbench service identity added to `openshell-admins` by mistake → `CreateWorkspace`/`DeleteWorkspace` and all-workspace selectors | All service identities | Keep it in `openshell-users` only; assert single-group membership (F13) |
| Sandbox code reads provider credentials attached to the workspace | All | Per-project workspace with per-project providers; never attach a shared credential to a multi-project workspace. Check per provider profile whether the sandbox sees the real key or a placeholder (platform K4 saw no MaaS key inside the sandbox) (F4) |
| Stolen projected token doubles as a Kubernetes API credential | O2, O5 | Projected volume audience = realm issuer only; test that the token fails against the Kubernetes API (F17) |
| Sandboxes of different projects share one Kubernetes namespace (`workspace_mode=shared`, upstream `openshell-driver-kubernetes/src/config.rs:99-120`) | All | Gateway-deployment decision (W4): `operator` mode renders sandboxes into pre-existing namespaces; until then don't treat workspaces as network isolation (F15) |
| Gateway gRPC reachable from every pod (platform `docs/reference/security-review.md` SR-07) | All | Depend on the SR-07 ingress NetworkPolicy (F16) |
| Two clusters presenting the same SA issuer URL | O2, O5 | Pin the issuer per Keycloak identity provider (F20) |

Review answers to the original open questions:
1. [upstream, verified] `openshell-user` can't create or delete workspaces: only `GetGatewayInfo`,
   `CreateWorkspace` and `DeleteWorkspace` need `platform_admin` (v0.1.3 `proto/openshell.proto:43,760,787`).
   Authorization is in `authz.rs` and `workspace_authz.rs`, not `guard.rs`. Workspace name visibility for
   non-members still needs a check (F3).
2. [upstream] No caller OIDC token reaches the sandbox; the sandbox holds its own gateway-minted session JWT,
   scoped to itself (F5-F7).
3. OpenShift's service account issuer: Keycloak must fetch `<issuer>/.well-known/openid-configuration`
   ([doc] RHBK 9.9). Check the cluster issuer and reachability from the Keycloak pod (read-only check).
4. Which service account do RHOAI workbench pods run as, and is it shared with other pods in the project?
   [doc] RHBK advises "do not use the default service account in a namespace". O2 needs a dedicated SA per
   workbench, or per project with only workbench pods using it.
5. Answered: the v0.1.3 SDK takes `bearer_token=str | Callable[[], str]`, called per RPC
   (`python/openshell/sandbox.py:630-640`). `ClientCredentialsAuth` supports only a client secret, so the client
   library does the client-assertion request itself and passes a callable. No SDK fork needed.
6. The SDK's OAuth calls (`httpx`) don't take a CA path at v0.1.3 (`docs/sdk-notes.md`), so a private Keycloak CA
   must be in the workbench's system trust store.

Accepted: anyone with `edit` on the project can act as the O2 identity (pod create or TokenRequest); restricting
TokenRequest isn't a real control. **O2's identity boundary is the project `edit` boundary** (F18). Use one SA per
workbench (RHOAI creates one; verify) for attribution and clean revocation.

## Recommendation (to confirm after review)

1. **Default: O2** (per-project confidential client, Kubernetes SA client authentication). No static secret in
   the workbench, short-lived credentials, uses a documented RHBK 26.6 feature. Together with per-project
   workspace membership and the SA-subject binding (both verified by negative tests), it keeps each project to its
   own OpenShell workspace. Accept that the gateway sees the project, not the person; the workbench records the
   OpenShift user who started it in MLflow trace attributes, which is **self-reported** by the workbench.
2. **Per-user lab option: O3**, for demos that need personal attribution. Paste the **access token only** (5 min);
   a refresh token is a replayable credential for up to 10 h and is allowed only in single-user lab projects.
   Revoking the user's session also ends their other Keycloak sessions.
3. **Investigate O6** (true per-user) and **O5**; drop them if the token doesn't reach the pod or support is unclear.
4. **Don't do O4** (keeps the platform's phishing decision) or O1 except as a fallback where RHBK is older than 26.6.

## Prototype outline for O2 (no cluster changes until approved)

1. Read-only checks: OpenShift SA issuer URL; RHBK version on the cluster (must be 26.6+ for Kubernetes identity
   providers); which SA workbench pods use.
2. Keycloak (realm owned by rhoai-maas; changes only by that session or with its GO): Kubernetes identity provider
   (alias `k8s-<cluster>`), confidential client `openshell-wb-<project>` with Client Authenticator "Signed JWT -
   Federated" bound to SA `system:serviceaccount:<project>:<sa>`, service accounts enabled, audience mapper
   `openshell-api-<gateway-ns>`, service-account user in group `openshell-users`.
3. Gateway: add the client's service-account `sub` as `user` member of workspace `<project>`.
4. Workbench: projected SA token volume with audience set to the Keycloak realm issuer and a short
   `expirationSeconds`; the client library posts a `client_credentials` request with
   `client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer` and the SA token as
   `client_assertion`, caches the access token until expiry, and never writes it to disk.
5. Tests:
   - token accepted by the gateway; the project identity lists only its own workspace;
   - another project's SA assertion against this client is rejected by Keycloak (F12, F19);
   - the projected token fails against the Kubernetes API (F17);
   - the token for this gateway is rejected by another gateway in the same realm (F10);
   - the service identity is only in `openshell-users` (F13);
   - inside the sandbox: no caller token in env or files; the sandbox JWT is denied for workspace listing and
     sandbox creation (F7); provider credentials visible to sandbox code are recorded per profile (F4).

## Review

Adversarial review by an opencode worker (GLM), 2026-12-18: `docs/reviews/auth-design-review.md`. Verdict: the
O2 default stands; no blocking findings. Claude verified F2 (`proto/openshell.proto:43,760,787`), F4
(`grpc/provider.rs:50-66`, with the live-K4 caveat above), F9 (`sandbox.py:630-640`) and F15 (`config.rs:99-120`)
against v0.1.3. All High findings are folded into the threat table, tests and recommendation above.
