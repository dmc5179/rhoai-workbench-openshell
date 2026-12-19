# Adversarial security review: `docs/auth-design.md` (W1 workbench → gateway auth)

Reviewer: opencode adversarial worker (GLM), 2026-12-18. Scope: options O1–O7, threat table,
recommendation (O2 default). Evidence: openshell upstream at tag v0.1.3, platform repo Keycloak
config, Red Hat docs as cited in the design. Tags: [verified] = read the code/doc; [inferred] = reasoning.

---

## Q1 — Authorization model with only realm role `openshell-user`

**F1. Design cites the wrong file for the RBAC question — but its conclusion survives. Medium (doc bug, no redesign needed). [verified]**
`guard.rs` (v0.1.3 `crates/openshell-server/src/auth/guard.rs:32-58`) only enforces that a
*sandbox* principal references its own sandbox (IDOR fix, issue #1354); user principals pass
through ("RBAC has already evaluated user scope at the router level"). The real policy is
`authz.rs:58-120` (method-level, from proto annotations) + `workspace_authz.rs` (membership).
No action on the design beyond fixing the citation.

**F2. `openshell-user` cannot create or delete workspaces. [verified]** Only three methods carry
`global_role: "platform_admin"`: `GetGatewayInfo`, `CreateWorkspace`, `DeleteWorkspace`
(v0.1.3 `proto/openshell.proto:43,760,787`). A per-project service identity **cannot**
create workspaces; workspace creation stays a platform-operator action. This resolves open
question 1 favorably for the design — but the design should state it as a property the
recommendation relies on.

**F3. `openshell-user` sees workspace *names* broadly; membership is enforced per operation. Medium. [verified]**
`ListWorkspaces`/`GetWorkspace` are `workspace_role: "user"` (`proto/openshell.proto:765-780`).
The middleware check only requires the realm role (`authz.rs:69-74`); the handler then checks
membership (`workspace_authz.rs` `authorize_workspace`). A workspace-scoped handler can still
authorize the *all-workspaces* selector only for platform admin (`workspace_authz.rs:99-103`,
`require_platform_admin`). [inferred] A non-member calling `GetWorkspace("<other>")` is
denied by the membership check; but the design should verify whether any list-style handler
returns names of workspaces the caller is not a member of before filtering (recon value is
low but nonzero). Not a blocker.

**F4. Provider credentials are redacted on read paths but injected into sandbox env by design. High (design gap). [verified]**
`crates/openshell-server/src/grpc/provider.rs:50-66`: gRPC responses redact credential
values to `"REDACTED"` — "Internal server paths (sandbox env injection) read credentials
from the store directly and are unaffected." So *any* sandbox in a workspace with an attached
provider receives the provider's live credentials in its environment. For this design that
means: if the shared gateway workspace has a MaaS (or other) provider attached, sandbox code
reads that provider's API key from env. The threat table has no row for "sandbox reads
workspace provider credentials"; the confused-deputy risk (a sandbox in project A's workspace
spending a shared provider's quota/credentials) must be either accepted in writing or
avoided by per-project workspaces with per-project providers. **Does not block O2**, but the
recommendation must add: never attach a shared credential to a multi-project workspace.

## Q2 — Can sandbox code obtain the caller's token or a gateway credential?

**F5/F6. No caller-OIDC-token path into the sandbox found. [verified]** The sandbox supervisor protocol
(`crates/openshell-core/src/sandbox_env.rs:13-220`) carries only: sandbox name/id, gateway
endpoint, the sandbox's *own* gateway-minted EdDSA session JWT (env or file; `auth/sandbox_jwt.rs:5-13,275-303`,
mounted at `/etc/openshell/auth/sandbox.jwt`, `container_paths.rs:47`), user-specified env,
TLS CA, network policy knobs. The caller's OIDC token is never placed in the sandbox. The gateway
HTTP surface (`auth/http.rs:57-64`) is `/auth/connect`, `/auth/oidc-config` (issuer+audience only),
`/.well-known/jwks.json`, `/.well-known/openid-configuration` — no endpoint returns a token.

**F7. The sandbox *does* hold a live gateway credential: its own session JWT. Medium. [verified]**
Sandbox code can read that JWT and call the gateway as `Principal::Sandbox`: refresh its own
token, supervisor RPCs, exec within its own sandbox. Scope is bounded to its own sandbox
(`guard.rs:44-56`; `sandbox_session.rs` lineage check). The design's test "sandbox lists only the
project's workspace" (auth-design.md:99-100) is the wrong assertion for a sandbox principal —
it never acts as a workspace user. Fix to: "sandbox JWT cannot call workspace-listing or
sandbox-creation methods" (denied via `ensure_sandbox_principal_scope`, `guard.rs:74-89`).

**F8. K8s-driver SA-token path: Low for our topology. [verified]** `K8S_SA_TOKEN_FILE`
(`sandbox_env.rs:216+`, `grpc_client.rs:375-381`) is the gateway driver's own business on
OpenShift; not a workbench-credential leak. No action.

**F9. Open question 5 answered: the v0.1.3 Python SDK accepts externally obtained tokens. [verified]**
`python/openshell/sandbox.py:627-646` — `SandboxClient(endpoint, ..., bearer_token=str|Callable[[], str],
...)`: "OIDC access token, or a zero-arg callable returning the current token (called per RPC;
supports runtime refresh)". `_BearerAuthInterceptor` (sandbox.py:162-183) invokes the callable per
call. `ClientCredentialsAuth` (sandbox.py:280+) only supports `client_secret` (string or callable),
not a JWT client assertion — so O2's client library must fetch the token itself (Keycloak
client-assertion exchange) and hand the resulting bearer to the SDK as a callable. No SDK fork
needed. The design's prototype step 4 already plans this; confirmed viable. Non-loopback endpoints
require TLS with client_credentials (sandbox.py:660-664) — same guard applies to our callable path
by construction.

---

## Q3 — Per-option attack paths the threat table misses

**F10. Token replay across gateways that share a realm and audience string. High. [verified+inferred]**
The gateway validates exactly one configured `aud` plus `iss` (`auth/oidc.rs:840-853`); nothing
else binds a token to a specific gateway. The platform audience `openshell-api-<ns>` blocks replay
**only** when every gateway has a distinct namespace: two gateways in one namespace (or any shared
audience) makes a workbench token for gateway A valid on gateway B — including CreateSandbox —
and all gateways share one Keycloak JWKS. Fix: state the invariant "one audience per gateway
namespace, never reused" and add a P5/P6 test that gateway A's token is rejected by gateway B.

**F11. Cross-project impersonation via copied SA tokens (O2). High. [inferred]**
The threat row says Keycloak "binds the client to one SA `sub`" — true, but the projected SA
token is bearer: anyone who reads the workbench's token file can use it *directly against
Keycloak* from anywhere reachable until expiry. Bound correctly (audience = realm issuer only),
it is useless against the Kubernetes API — protection = short expiry + restricted audience + sub
binding, not "binding" alone. Reword the threat row accordingly.

**F12. Missing Keycloak SA subject binding = any SA token accepted. High. [verified config]**
The existing `configure-openshell-clients.sh` creates no service-account clients at all (no
`serviceAccountsEnabled`, no federated authenticator) — the O2 client automation is net-new.
If `openshell-wb-<project>` is created with `serviceAccountsEnabled: true` but **without** the
"Signed JWT - Federated" authenticator bound to the exact SA `sub`, any bearer of the client
secret (or, in public-mode misconfiguration, anyone) can mint tokens as that client's SA. The
design's prototype lists the binding (auth-design.md:90-93) but has no negative test. Add: "a
*different* SA's assertion against the same client must be rejected by Keycloak."

**F13. Privilege escalation to `openshell-admin` via group-mapping mistakes. Medium. [verified config]**
Realm roles come through groups (`keycloak-design.md:28`, groups `openshell-admins`/`openshell-users`
in `configure-openshell-clients.sh`). If the workbench client's SA user is added to
`openshell-admins` by mistake, it becomes platform admin: CreateWorkspace/DeleteWorkspace and
all-workspaces selectors unlock (`workspace_authz.rs:99-103`). Mitigation: keep the SA in
`openshell-users` only (prototype step 2) and assert single-group membership in the P5 checks.

**F14. Refresh-token exposure (O3) is understated. Medium. [inferred]**
The design keeps the platform's device-grant ban (O4) — correct
(`keycloak/realm-import.yaml:109-114`). For O3, a pasted *refresh* token is replayable within
SSO max (10 h, `keycloak-design.md:37-38`, `realm-import.yaml:151-155`) from any host that can
reach Keycloak; "document the risk" is weak. Stronger: paste the **access token only** (5 min) or
accept the 10 h exposure explicitly. Also, O3's "revoke the user session" revokes *all* of the
user's sessions (workbench + laptop). Not a blocker; wording fix.

**F15. The design ignores `workspace_mode=shared` in the deployed gateway. Medium. [verified]**
The gateway config sets `workspace_mode=shared` (`security-review.md:68`). Upstream, that maps
workspaces to K8s namespaces for the *compute driver* (`openshell-driver-kubernetes/src/config.rs:99-120,
611-613`): all workspaces' sandboxes render into one namespace. Gateway RBAC is unaffected, but
different projects' sandboxes share a K8s namespace (same NetworkPolicy scope). The design's W4/W5
treat "per-project workspace" as isolation; at the K8s layer it is not, unless the gateway uses
`managed`/`operator` mode or the driver's per-workspace NetworkPolicies are verified. State this;
it is a gateway-deployment decision, not an auth decision. Not a blocker.

**F16. The gateway API is reachable cluster-wide today (SR-07) — replay surface is real. Medium (compensating control needed). [verified]**
"the gateway pod itself has no ingress NP, so its gRPC service (TLS, JWT-auth) is reachable from
every pod in the cluster" (`security-review.md:147-149`). Short O2 tokens shrink the window, but
the design's P5 NetworkPolicy should be complemented by the SR-07 ingress NP, referenced as a
dependency. Does not block.

---

## Q4 — O2 requirements: what must be true for the projected SA token to be safe

**F17. Conditions for O2 safety (all must hold). [verified where noted]**
1. **Audience:** the projected token volume must request `audiences: [<realm issuer URL>]` and
   nothing else (auth-design.md:95-96 has this). A token carrying the Kubernetes API audience too
   would double as a live Kubernetes credential when exfiltrated — forbid multi-audience volumes
   and add the negative test: the stolen token file must fail against the Kubernetes API. RHBK's
   Kubernetes IdP validates the assertion against the SA issuer's discovery document ([verified]
   "Signed JWT - Federated (Kubernetes Service Accounts)" exists upstream — keycloak 26.7 issue
   #48024, Server Admin Guide; [inferred] exact `aud` expectations to confirm live, open question 3).
2. **Expiry:** `expirationSeconds` short (≤ 3600 s); kubelet rotates projected tokens
   (BoundServiceAccountTokenVolume, OCP default). [inferred]
3. **Which SA:** a dedicated SA used only by workbench pods (design open question 4; RHBK's
   "do not use the default service account" per the design citation). [inferred] RHOAI creates one
   SA per workbench — verify the name in the read-only check.
4. **Issuer reachability + trust:** the Keycloak pod must fetch `<issuer>/.well-known/
   openid-configuration` and trust the *cluster* CA that signs it — add the cluster CA bundle to
   the IdP config, not just the Keycloak CA (`security-review.md:69` shows private PKI is normal). [inferred]

**F18. "Is anyone with `edit` able to mint the identity?" — Yes, unavoidably. [inferred]**
`edit` includes pod-create (creating a pod with that SA yields projected tokens for it) and
`create` on `serviceaccounts/token` (TokenRequest), so "project editors can act as the workbench
identity" (auth-design.md:47-49) is exactly true for O2. Restricting TokenRequest RBAC closes
nothing (pod-create suffices): **SA token minting restriction is not a meaningful control here**;
the design's stance is correct. Add: (a) state explicitly that O2's identity boundary == project
`edit` boundary; (b) prefer a per-workbench SA (RHOAI already creates one) for attribution and
clean revocation; (c) confirm with `oc adm policy who-can create serviceaccounts/token -n <project>`
during the read-only checks.

**F19. The O2 project binding lives at the client, not the IdP. High (test required). [inferred]**
One cluster has a single SA issuer for all namespaces; the IdP check binds to the *cluster*, not
the project. The project binding is entirely the client authenticator's SA-sub config
(`system:serviceaccount:<project>:<sa>`). If it is dropped (F12), any principal in any namespace
with a token for *their own* SA can present it to `openshell-wb-<project>` and inherit that
project's workspace membership. Most dangerous single O2 misconfiguration; the F12 negative test
is mandatory.

**F20. Cloned clusters sharing an issuer URL defeat per-cluster IdP aliases. Medium. [inferred]**
The prototype's `k8s-<cluster>` alias (auth-design.md:90-91) is good, but if two clusters present
the same issuer URL, a cluster-B SA token validates against cluster-A's IdP. Pin the issuer per
IdP and document that cloned clusters must use distinct issuer URLs or rotate the SA signing key.

---

## Q5 — Errors, unsupported claims, and overstatements in the recommendation

**F21. "O2 … keeps each project to its own OpenShell workspace" — overstatement. Low. [verified]**
Isolation comes from the two configuration steps (workspace membership, F12/F19 SA-sub binding),
not from O2 itself. A mis-scoped member-add or a shared gateway workspace collapses the property. Reword
to: "O2 + per-project workspace membership (prototype steps 2-3) keeps each project to its own
workspace, verified by test."

**F22. O2 doc citations are consistent with upstream Keycloak but two KCS claims remain unverified here. Low. [verified-partial]**
[verified] "Signed JWT - Federated (Kubernetes Service Accounts)" exists as a Keycloak client
authenticator (keycloak 26.7 release notes, issue #48024; Server Admin Guide). [not verified here,
design already marks] KCS 7143879 (O5) and KCS 5445811 (O6) — keep the design's "confirm" notes;
do not cite KCS numbers in anything published until read (docs.redhat.com blocks fetches; use OKP).

**F23. O3 "pastes a short-lived token or refresh token" — prefer access-token-only. Low. [inferred]**
With a 5-minute access token (realm config, `keycloak-design.md:37-38`), pasted access tokens are
tedious but bounded; pasted refresh tokens live up to SSO max (10 h) and are replayable from any
host that can reach Keycloak. The recommendation should pick one: access-token-only for anything
shared; refresh-token pasting only in single-user lab projects. Also note O3's "revoke the user
session" kills the user's other Keycloak sessions.

**F24/F25. Two Low wording fixes in the recommendation and threat table. [inferred/verified]**
(i) "The workbench repo logs the OpenShift user … alongside each sandbox call (MLflow trace
attributes)" — the workbench, not the gateway, writes that attribute; a compromised workbench can
attribute to any user. Keep, but add "self-reported by the workbench"; true person⇒action
attribution needs O6. (ii) The O2 column "Stolen long-lived secret … Low" should add two
conditions: "audience restricted to the realm issuer" (else the token may double as a K8s API
credential) and "editors can read the token file" (already covered by the editors row).

**F26. Prototype test list (auth-design.md:99-100) needs three more negative tests. Medium (test gap).**
(a) different-SA assertion against the same client rejected (F12/F19); (b) stolen SA-token file
fails against the Kubernetes API (F17.1); (c) sandbox JWT denied for workspace-listing and
sandbox-creation methods (F7). Keep the existing "sandbox lists only the project's workspace" test
but run it with the *project identity*, not the sandbox principal (currently ambiguous).

---

## Summary

| # | Severity | Blocks recommendation? | One-line finding |
|---|---|---|---|
| F1 | Medium | No | Design cites `guard.rs` for RBAC; the policy is `authz.rs` + `workspace_authz.rs` |
| F2 | Info | No | `openshell-user` cannot create/delete workspaces (platform-admin only) |
| F3 | Medium | No | Workspace-name visibility/recon behavior should be confirmed against handlers |
| F4 | High | No (add to design) | Provider credentials are injected into sandbox env; shared providers ⇒ shared secrets |
| F5-F9 | Info/Low | No | Sandbox holds gateway-minted JWT, not the caller's token; no token-returning endpoint; sandbox JWT is real but bounded (fix the prototype test, F7); SDK callable bearer needs no fork |
| F10 | High | No (add invariant+test) | Cross-gateway token replay when realm/audience shared; per-namespace audience is the only guard |
| F11 | High | No (wording) | Cross-project protection = short expiry + audience + sub binding; not binding alone |
| F12/F19 | High | No (mandatory test) | Missing "Signed JWT - Federated" SA-sub binding ⇒ cross-project impersonation via own-namespace SA tokens |
| F13 | Medium | No | Group-mapping mistake ⇒ `openshell-admin` escalation; assert single-group membership |
| F14/F23 | Medium | No | O3: prefer access-token-only; refresh token = 10 h replayable credential |
| F15 | Medium | No | `workspace_mode=shared` puts all projects' sandboxes in one K8s namespace |
| F16 | Medium | No | Gateway gRPC reachable cluster-wide until SR-07 ingress NP lands |
| F17 | Info | No | O2 conditions: realm-issuer-only audience, short expiry, dedicated SA, cluster CA trust |
| F18 | Info | No | `edit` can mint the identity by pod-create and TokenRequest; restriction is not a real control |
| F20 | Medium | No | Cloned-cluster issuer collision: pin issuer per IdP, document key rotation |
| F21 | Low | No | "O2 keeps projects isolated" is config-dependent, not inherent — reword |
| F22 | Low | No | KCS 7143879 / 5445811 unverified; keep "confirm" flags |
| F24/F25 | Low | No | MLflow attribution is self-reported; O2 "Low" row needs two conditions added |
| F26 | Medium | No | Three negative tests missing from the prototype checklist |

**Verdict: the O2-default recommendation stands.** No finding blocks it. The four High findings
(F4, F10, F11/F12/F19) are all handled by adding explicit invariants, config checks, and negative
tests to the design and the P5/P6 acceptance lists — not by changing the choice of option.
