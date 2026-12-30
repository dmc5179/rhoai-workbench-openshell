# P15 direct gateway-Service egress design

> **Status: DESIGN, not built, not tested.** This document describes an unapplied option. No cluster was
> contacted while producing it. The workbench/OpenShell combination remains lab-only and is not a Red Hat
> support statement.

## Recommendation

Have the workbench dial the OpenShell gateway `ClusterIP` Service directly while retaining the gateway Route host
as the gRPC TLS and HTTP/2 authority. Have O2 token exchange use a separate, TLS-enabled Keycloak Service URL.
Configure RHBK 26.6 with its public URL as the fixed frontend hostname and `backchannelDynamic: true`, and serve
the internal Keycloak Service with an OpenShift service-serving certificate. Inject the service CA into the
workbench trust bundle.

The resulting settings are:

```text
OPENSHELL_ENDPOINT=https://<gateway-route-host>:443
OPENSHELL_GATEWAY_CONNECT_ADDRESS=<gateway-svc>.<gateway-ns>.svc:8080
OPENSHELL_TOKEN_URL=https://<keycloak-svc>.<keycloak-ns>.svc:8443/realms/<realm>/protocol/openid-connect/token
OPENSHELL_TOKEN_CONNECT_ADDRESS=
```

`OPENSHELL_TOKEN_CONNECT_ADDRESS` is a proposed variable, not implemented. The empty value means that HTTPX
dials the host in `OPENSHELL_TOKEN_URL`. The current gateway CA remains in `OPENSHELL_GATEWAY_CA`; the Keycloak
service CA must be in `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, or system trust.

This design removes the router and external load balancer from both workbench flows. It also removes all
load-balancer `ipBlock` entries from the Notebook egress policy. It does not remove the public gateway or Keycloak
Routes, which remain useful to external clients and establish the public OIDC issuer identity.

## 1. Gateway certificate and verified name

### What the certificate contains

At pinned upstream OpenShell v0.1.3 (`e1f3c82c`):

- The chart derives SANs for the release Service name, `<service>.<namespace>.svc`, and
  `<service>.<namespace>.svc.cluster.local` (`v0.1.3:deploy/helm/openshell/templates/_helpers.tpl:365-380`).
- The cert-generation Job passes those names, `127.0.0.1`, and every configured
  `pkiInitJob.serverDnsNames`/`serverIpAddresses` value as repeated `--server-san` arguments
  (`v0.1.3:deploy/helm/openshell/templates/certgen.yaml:100-120`).
- Certificate generation puts the resulting values in `subject_alt_names`, sets only the descriptive subject
  CN to `openshell-server`, and signs it with `openshell-ca`
  (`v0.1.3:crates/openshell-bootstrap/src/pki.rs:55-94`).
- The OpenShift Route is passthrough and sends encrypted traffic to the Service's `grpc` port, so the gateway,
  not the router, presents this certificate (`v0.1.3:deploy/helm/openshell/templates/route.yaml:29-50`).

The platform installer fixes the release/Service name to `openshell`, adds the configured gateway Route host and
both Service DNS forms to `pkiInitJob.serverDnsNames`, then creates a passthrough Route for that same host
(platform repo `installer/install.py:713-745`). Therefore its
generated certificate contains the Route host and Service DNS SANs. A manually installed chart still gets the
Service DNS SANs automatically; its Route host must be supplied through `pkiInitJob.serverDnsNames`.

### What the client verifies

Without a connect override, SDK 0.1.3 gives the configured endpoint directly to `grpc.secure_channel`; gRPC uses
the supplied CA roots and verifies the endpoint name (`v0.1.3:python/openshell/sandbox.py:627-700`). Thus today's
passthrough-Route client verifies the Route host against a SAN in the gateway certificate. It does **not** rely on
`CN=openshell-server`.

When `OPENSHELL_GATEWAY_CONNECT_ADDRESS` is set, the existing version-pinned adapter dials that address and sets
both `grpc.ssl_target_name_override` and `grpc.default_authority` to the host in `OPENSHELL_ENDPOINT`
(`python/wb_openshell/_sdk_adapter.py:14-50`). For this design:

- TCP target: `<gateway-svc>.<gateway-ns>.svc:8080`.
- Verified TLS name and HTTP/2 `:authority`: `<gateway-route-host>`.
- Trust anchor: the gateway's `openshell-ca` in `OPENSHELL_GATEWAY_CA`.

No chart change or extra SAN is needed with the platform installer because it already adds the Route host. The
client-side override is needed only to preserve the Route host while dialing a different address. An equally
valid but less compatible alternative is to set `OPENSHELL_ENDPOINT` to the Service DNS name and use SDK 0.1.3
normally; the certificate already has that SAN. Keeping the public authority avoids changing the logical gateway
identity and exercises the same name pin used by external clients.

## 2. SDK/gRPC hook and proposed library change

SDK 0.1.3 exposes `endpoint`, TLS material, bearer authentication, and timeout, but no channel-options argument
(`v0.1.3:python/openshell/sandbox.py:630-640,675-700`). gRPC Python does support the required channel options.
This repository already supplies them in `create_routed_sandbox_client()` and deliberately fails closed unless
the installed package is exactly `openshell==0.1.3` (`python/wb_openshell/_sdk_adapter.py:14-50`). No new gRPC
hook is required for the Service address.

The remaining blocker is target coupling. `from_env()` currently reads one connect address and passes it to both
the O2 HTTP token provider and `SandboxRunner` (`python/wb_openshell/config.py:28-39,49-58`). The token provider's
`AuthorityRoutingTransport` preserves the token URL's Host and TLS SNI while changing its TCP target
(`python/wb_openshell/auth.py:50-77`; `python/wb_openshell/_routing.py:38-75`). That was appropriate when both
public hosts were sent to one in-cluster router, but it would incorrectly send a Keycloak request to the gateway
Service here.

Proposed patch (documentation only; do not apply as part of this design):

```diff
diff --git a/python/wb_openshell/config.py b/python/wb_openshell/config.py
@@
-    connect_address = values.get("OPENSHELL_GATEWAY_CONNECT_ADDRESS", "").strip() or None
+    gateway_connect_address = (
+        values.get("OPENSHELL_GATEWAY_CONNECT_ADDRESS", "").strip() or None
+    )
+    token_connect_address = (
+        values.get("OPENSHELL_TOKEN_CONNECT_ADDRESS", "").strip() or None
+    )
@@
-            connect_address=connect_address,
+            connect_address=token_connect_address,
@@
-        connect_address=connect_address,
+        connect_address=gateway_connect_address,
```

Also add `OPENSHELL_TOKEN_CONNECT_ADDRESS` to the documented/tested environment contract. It must not silently
fall back to the gateway address. Existing internal-router manifests that intentionally route both flows through
one target must explicitly set both variables to that router address. Unit tests should prove that the two
targets are independent and that an unset token target uses the URL's own host.

For the recommended Keycloak path, `OPENSHELL_TOKEN_URL` itself contains the internal Service DNS name, so no
HTTP connect override is necessary. This is important: an OpenShift service-serving certificate covers the
Service DNS name, not the public Route name. Preserving public SNI while dialing that Service would fail hostname
verification.

## 3. Keycloak path and token validation

### Required RHBK shape

The platform development CR currently enables HTTP, fixes a public hostname, and trusts `X-Forwarded-*` headers
(platform repo `installer/keycloak-dev-guide.md:189-221`). It
is designed for an edge-terminated Route and does not configure an HTTPS service-serving certificate or dynamic
backchannel. That current shape is insufficient for this route-free token request.

RHBK 26.6 documents `spec.hostname.backchannelDynamic: true` as a first-class Operator field and requires
`spec.hostname.hostname` to be a full URL when it is enabled (RHBK 26.6 *Operator Guide*, section 4.1.1; *Server
Configuration Guide*, sections 8.3, 8.7.2, and 8.9). The intended platform-owned CR change is conceptually:

```yaml
spec:
  http:
    httpEnabled: true
    httpsPort: 8443
    tlsSecret: "<keycloak-service-tls-secret>"
  hostname:
    hostname: "https://<keycloak-public-host>"
    backchannelDynamic: true
```

The generated Keycloak Service must be annotated with
`service.beta.openshift.io/serving-cert-secret-name: <keycloak-service-tls-secret>`, and the named Secret must be
mounted through `spec.http.tlsSecret`. OpenShift service-serving certificates cover the Service DNS identity; a
ConfigMap annotated `service.beta.openshift.io/inject-cabundle: "true"` supplies the CA to clients (OCP 4.22
*Security and compliance*, section 3.3.3). Whether the RHBK Operator preserves a direct annotation on its
generated Service, or needs a separately managed Service selecting the Keycloak pods, is **unverified** and must
be decided and tested by the Keycloak owner before this option is built.

The workbench sends the token request to the internal HTTPS URL and therefore verifies the Keycloak Service DNS
name. With fixed public `hostname` plus dynamic backchannel, RHBK is expected to keep the realm/token issuer at
`https://<keycloak-public-host>/realms/<realm>` while allowing backend endpoints to be reached through the
internal request authority. This issuer behavior is documented at the feature level but is **not measured here**;
the live plan explicitly verifies it.

That public `iss` is required. The gateway installer configures its OIDC issuer directly from the public issuer
value (platform repo `installer/install.py:718-734`), and
OpenShell v0.1.3 requires exact configured `iss` and `aud` values plus `exp` and `sub`
(`v0.1.3:crates/openshell-server/src/auth/oidc.rs:842-867`). The O2 projected Kubernetes token likewise retains
the public realm issuer URL as its sole audience. Changing only the network path and token endpoint authority
does not change either gateway validation input.

### Alternative: retain only the Keycloak Route

A narrow Keycloak-only Route allowance avoids changing the RHBK deployment. It does not meet this design's
no-load-balancer-`ipBlock` goal on clusters where Route DNS resolves externally, and the in-cluster router path
still fails when the router requires PROXY protocol. It is therefore a fallback, not the recommendation. If used,
the egress policy must explicitly allow only the current Keycloak path; do not reuse the gateway Service address
as `OPENSHELL_TOKEN_CONNECT_ADDRESS`.

## 4. NetworkPolicy design

The unapplied overlay in `manifests/notebook-egress/overlays/gateway-service` replaces the router rule with:

1. UDP/TCP 5353 to the `openshift-dns` namespace.
2. TCP 8080 to `<gateway-ns>`.
3. TCP 8443 to `<keycloak-ns>`.

The namespace values are placeholders. Ports must be checked against the actual Services before application.
Namespace-only destinations deliberately avoid depending on operator-owned pod labels; the port restriction and
the destination namespaces are the boundary. A stable Keycloak pod selector can be added after its generated
labels are verified live.

The gateway side also needs `manifests/gateway-networkpolicy/networkpolicy.yaml`. It permits the gRPC port from
namespaces labelled `openshell.io/workbench-client=true` and separately retains ingress-controller access
(`manifests/gateway-networkpolicy/networkpolicy.yaml:8-31`). This complements the platform SR-07 policy. The
platform policy currently permits gateway 8080 only from the router namespace, managed sandbox pods, and the
dashboard in the gateway namespace
(platform repo `gitops/base/networkpolicy-gateway-ingress.yaml:1-38`).
Kubernetes ingress policies are additive, so the workbench-client policy adds only the labelled-namespace path;
it must select the same gateway pods and port as the platform policy.

The overlay does not create policy in the Keycloak namespace. If that namespace has ingress isolation, its owner
must add a separate policy allowing TCP 8443 from approved workbench namespaces (prefer the same
`openshell.io/workbench-client=true` namespace label) to the verified Keycloak pod selector. If it has no ingress
isolation, the Notebook egress rule is sufficient for connectivity but does not reduce who else can reach
Keycloak; that broader boundary belongs to the shared Keycloak deployment, not this client overlay.

NetworkPolicy selects a pod, not a container. The Notebook policy therefore also restricts its injected
`kube-rbac-proxy` sidecar. Browser access to the workbench must be a live acceptance check; any sidecar egress
found necessary should receive a specific destination rule, not a broad allow.

**Gap: other workbench destinations (added in review, 2026-12-30).** The overlay replaces the router rule, so it
also removes every other route-based destination the notebook used through the router: the RHOAI MLflow tracking
server (needed for P7 traces) and the public MaaS host that the agent loop calls directly (W6, the LangGraph
example). Before this overlay can be used with MLflow or a direct MaaS call, each of those needs its own route-free
rule (for example the MLflow Service in its namespace, the in-cluster MaaS path if its NetworkPolicies admit the
project) or a documented exception. Sandbox-side MaaS calls go through the gateway provider and are not affected.
Live test steps 6 and 9 must include an MLflow trace and a direct MaaS call from the loop.

## 5. Risks and trade-offs

| Option | Benefits | Risks and operating cost |
|---|---|---|
| Direct gateway and Keycloak Services (recommended) | No router, load balancer, PROXY protocol, or LB IP rotation; namespace-scoped policy | Requires RHBK HTTPS/backchannel and service-CA work; proposed client target split; cross-namespace Service and policy ownership; not live-tested |
| External Route with `ipBlock` | Already passed live with existing auth/cert shape | LB addresses rotate; policy becomes stale; route traffic leaves/re-enters the cluster; ISO NLB assumptions differ |
| `router-internal-default` | No external LB and preserves both public authorities with one target | Direct TLS fails when `ROUTER_USE_PROXY_PROTOCOL=true`; behavior depends on ingress-controller deployment; still couples two destinations |

Additional direct-Service risks:

- The gRPC override uses private SDK 0.1.3 fields. The adapter intentionally rejects other versions, so upgrades
  need a source review and tests.
- Anyone able to modify the workbench ConfigMap can redirect the TCP targets. Keep routing configuration
  administrator-owned and retain both egress and ingress policy controls.
- Namespace selectors trust namespace labels. `kubernetes.io/metadata.name` is Kubernetes-managed; the gateway
  admission rule additionally uses the administrator-applied `openshell.io/workbench-client=true` label.
- Dynamic Keycloak backchannel changes URL generation for all backend clients of that RHBK instance. Test other
  clients before adopting it on a shared realm.
- A service CA is cluster-local and rotates. Use injected bundles and restart/reload behavior that observes
  rotation; never copy a one-time CA into an image.

## 6. Numbered live test plan (later, with approval)

1. **Preflight identity and ports.** Read the gateway and Keycloak Services, endpoints, pod selectors, namespace
   labels, and ports. Pass: placeholders resolve to exactly one intended Service path each, gateway TCP 8080 and
   Keycloak HTTPS 8443 (or documented configured equivalents).
2. **Certificate inventory.** Inspect only public certificate data. Pass: gateway certificate SANs include the
   configured Route host and Service DNS names; Keycloak's service-serving certificate SAN covers the exact
   Service DNS name; both chains validate against their mounted CA bundles.
3. **RHBK hostname behavior.** Request discovery and a federated-JWT token through the internal HTTPS Service
   URL. Pass: TLS verifies the Service DNS name, the token exchange is HTTP 200, discovery/backchannel URLs are
   usable internally, and the access token `iss` remains the public realm URL.
4. **Token invariants.** Inspect only non-secret JWT claims in a controlled test. Pass: the projected assertion's
   sole `aud` is the public realm issuer; the access token has the configured public `iss`, gateway `aud`, required
   user role, and expected service-account-user `sub`; another project's assertion is rejected.
5. **Gateway TLS override.** Run the library with the public `OPENSHELL_ENDPOINT` and gateway Service connect
   address. Pass: gRPC connects without the router, verifies the Route-host SAN against `openshell-ca`, and a
   deliberately wrong authority or CA fails closed.
6. **End-to-end workbench operation.** Create a sandbox, run the Python template, and delete it. Pass: output is
   `45`, the sandbox reaches Ready, and its pod and PVC are removed. Repeat the denied-egress probe; pass remains
   a blocked connection with a non-zero exit.
7. **Policy positive and negative checks.** Apply the Notebook overlay and complementary gateway ingress policy.
   Pass: the labelled workbench reaches only DNS, gateway 8080, and Keycloak 8443; an unlabelled namespace cannot
   reach gateway 8080; the workbench cannot reach router port 443, external Route/LB addresses, or unrelated pods
   and ports in either destination namespace.
8. **No-router evidence.** Observe approved flow logs or gateway/Keycloak connection source data during one run.
   Pass: flows terminate at the two ClusterIP Services and no workbench flow reaches `openshift-ingress` or an
   external load-balancer address.
9. **Workbench browser and sidecars.** Open the workbench through its normal RHOAI route, restart it, and repeat.
   Pass: `kube-rbac-proxy`, notebook UI, kernel, MLflow injection, and culling/restart behavior still work. Add
   only evidenced destination-specific rules if a sidecar requirement is found.
10. **Rollback and cleanup.** Restore the previously approved policy/configuration and remove all throwaway
    resources. Pass: no test Sandbox, PVC, namespace label, temporary certificate object, or token artifact
    remains, and the original external clients still authenticate.

