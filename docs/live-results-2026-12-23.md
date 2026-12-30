# Live results, 2026-12-23: workbench gateway (step 4) and P6

Environment: RHOAI 3.5.2 cluster with the RHOAI 3.6 GA OpenShell image set (chart 0.1.3), realm `openshell-lab`
(RHBK 26.6.9). The gateway runs the supervisor CA workaround: a derived supervisor image that trusts the
cluster ingress CA (see the agent repo's `docs/supervisor-ca-trust.md`, RHAIRFE-4150). Gateway in its own
namespace (`<gateway-ns>`), workbench in a project namespace (`<project>`), workspace `<workspace>`.

## Results

| Check | Result |
|---|---|
| Gateway install (platform installer) | PASS. Only cluster-scoped objects: the `openshell-node-reader-<gateway-ns>` ClusterRole and binding (read-only plus `tokenreviews` create) |
| CA workaround (`helm upgrade`, `supervisor.image.*` only) | PASS. Dry-run diff: `supervisor_image` and its config checksum |
| Projected token | PASS. `aud` = realm issuer URL only, `sub` = `system:serviceaccount:<project>:openshell-workbench`, TTL 600 s, mounted only in the workbench container |
| Federated-JWT exchange | PASS after the library fix below. Access token `sub` = the client's service-account user id, `azp` = the per-project client, `aud` includes the gateway API audience |
| Workspace membership | Service-account user added with role `user` (not admin) |
| Run code in a sandbox from the workbench | PASS (`sum=45`) |
| Denied egress from the sandbox | PASS (`curl https://example.com`: connect refused, rc 7) |
| MaaS call from the workbench loop | PASS. SDK-created sandbox with `providers=["maas"]` and a policy allowing `/usr/bin/curl` to the MaaS host; the sandbox saw only the placeholder; HTTP 200 from `qwen3-8b` |
| Cleanup | Sandboxes and their PVCs deleted; MaaS key in 0 artifact files |

## Findings

1. **Federated-JWT token request must not send `client_id`.** RHBK 26.6's federated-jwt authenticator finds the
   client from the assertion's issuer and subject; with `client_id` present it compares it with the JWT `sub`
   and returns `invalid_client: client_id parameter does not match sub claim`. Fixed in
   `python/wb_openshell/auth.py` (test updated).
2. **OpenShell 0.1.3 caps sandbox names at 19 characters** (`name exceeds maximum length`). Fixed in
   `python/wb_openshell/client.py` (`_name_prefix` now at most 12 characters; new test).
3. **The default RHOAI sandbox image has no `python3`.** `SandboxRunner.run(code=...)` sends code to `python3 -`
   and gets exit 127 there, and notebook 01 printed nothing instead of failing. Either use a sandbox image with
   Python (a workload template) or run argv commands; the notebook should check `exit_code`. Closed 2026-12-28
   by P14 (live: the `ubi9/ubi` template prints 45; see the P14 section below).
4. **Gateway CA for the client.** The passthrough route presents the gateway's own certificate (`CN=openshell-server`,
   issuer `openshell-ca`), not the ingress CA. The workbench CA ConfigMap must hold the gateway CA (public cert; the
   CLI stores it as `mtls/ca.crt`) plus the ingress CA for Keycloak.
5. **Endpoint host.** The client endpoint must be the gateway Route host (`gateway-<gateway-ns>.<apps>`); a wrong
   host lands on the router's default certificate and grpc reports `missing selected ALPN property`.
6. **Egress NetworkPolicy for routes.** Route hostnames resolve to the router's external load balancer, so the
   traffic leaves the cluster; an egress `namespaceSelector` for the router namespace never matches. The test used
   `ipBlock` /32s for the router load balancer IPs (fragile if they rotate). Sturdier: point the client at
   `router-internal-default.openshift-ingress.svc` with the right SNI/Host and allow that namespace (not tested).
   The policy also covers the `kube-rbac-proxy` sidecar, so browser access through it may fail with egress locked down.
   P15 live 2026-12-28: the router path fails where the router needs PROXY protocol (section below); still open.
7. **The library can't attach providers or policy.** `SandboxRunner` calls `create(workspace, name)` only; the
   MaaS check used the SDK directly with a `SandboxSpec` (`providers`, `policy` with
   `NETWORK_ENFORCEMENT_MODE_ENFORCE` and `NETWORK_ACCESS_PRESET_READ_WRITE`; L7 `rest` needs an access preset or
   rules). Add spec support to the library. Closed 2026-12-28 by P13 (live: MaaS call through
   `from_env(spec=...)`, placeholder only, HTTP 200).

Logs: `out/p6/` (not tracked).

## Live 2026-12-28: P15 notebook egress through the in-cluster router

**Result: FAIL on this cluster (design finding).** The default IngressController publishes through an AWS
Classic load balancer and the router runs with `ROUTER_USE_PROXY_PROTOCOL=true`. From the notebook, TCP to
`router-internal-default.openshift-ingress.svc:443` connects, but the router resets the TLS ClientHello
(`ConnectionResetError [Errno 104]`, also with the correct SNI) because it expects a PROXY protocol header
first. The library's token exchange failed the same way. With the router NetworkPolicy applied, the direct
load-balancer path was blocked, as intended. Ingress configuration is cluster-owned and was not changed.

The lab was rolled back to the ipBlock overlay with the current load-balancer IPs and without
`OPENSHELL_GATEWAY_CONNECT_ADDRESS`. With it, the token exchange and sandbox run returned `sum=45` and
denied egress from the sandbox still gave `rc=7`.

Consequences:

- `connect-address` through `router-internal-default` works only where the router does not require PROXY
  protocol. Check `ROUTER_USE_PROXY_PROTOCOL` on `deploy/router-default` in `openshift-ingress` first.
- The ipBlock overlay goes stale when the load-balancer IPs change; they changed when the cluster was
  resumed on 2026-12-28.
- Design option, not built: a route-free in-cluster path to the gateway Service. gRPC can keep TLS name
  pinning to the route host because the passthrough route already presents the gateway's own certificate.
  It needs the gateway's ingress NetworkPolicy to allow the workbench namespace, and the Keycloak token
  endpoint still needs a reachable path that presents a certificate valid for its public name.

Logs: `out/p6/p15.log`, `out/p6/p15-ipblock.log` (not tracked).

## Live 2026-12-28: P14 Python in sandboxes

**Result: PASS** with an image change. The gateway administrator created the workload template
`python-safe` in workspace `wb-test` through the SDK (`SandboxTemplateClient.create`; CLI 0.1.7 has no
template command), and the notebook ran the library with `OPENSHELL_ALLOWED_TEMPLATES=default,python-safe`.

- First image `ubi9/python-312` (digest-pinned): the sandbox used it (`/opt/app-root/bin/python3`, Python
  3.12.16, random UID), but `run(code=...)` failed with exit 1: `Fatal Python error: init_import_site ...
  PermissionError`. The default sandbox filesystem policy does not allow reads of `/opt`, where the image's
  venv lives. `/usr/bin/python3.12` in the same sandbox printed 45.
- Template recreated with `registry.access.redhat.com/ubi9/ubi@sha256:2d21cd0f4df65ece0483d3c4469887d09070077ebef20efb9f3da67016718096` (system `/usr/bin/python3` = 3.9): `run(code=...)`
  printed `45`.
- Default image: `run(code=...)` raised `PythonRuntimeUnavailableError` with the template guidance.
- SDK detail: `TlsConfig(ca_path=...)` needs a `pathlib.Path` in openshell 0.1.3; a string fails with
  `AttributeError: 'str' object has no attribute 'read_bytes'` (docs example fixed).

Logs: `out/p6/p14.log`, `out/p6/p14-ubi.log` (not tracked).
