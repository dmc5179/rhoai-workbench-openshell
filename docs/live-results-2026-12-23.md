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
   Python (a workload template) or run argv commands; the notebook should check `exit_code`. Open.
   Fix: see P14 (local, live test pending).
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
   Fix: see P15 (local, live test pending).
7. **The library can't attach providers or policy.** `SandboxRunner` calls `create(workspace, name)` only; the
   MaaS check used the SDK directly with a `SandboxSpec` (`providers`, `policy` with
   `NETWORK_ENFORCEMENT_MODE_ENFORCE` and `NETWORK_ACCESS_PRESET_READ_WRITE`; L7 `rest` needs an access preset or
   rules). Add spec support to the library. Open.
   Fix: see P13 (local, live test pending).

Logs: `out/p6/` (not tracked).
