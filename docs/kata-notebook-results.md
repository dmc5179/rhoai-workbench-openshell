# Track 2 live results: a Notebook with `runtimeClassName: kata` (P9)

Run 2026-12-19 on the shared test cluster (RHOAI **3.5.2**, OpenShift sandboxed containers with a nested-virt
Kata node, RuntimeClass `kata` with handler `kata`). Dan approved; rhoai-maas gave the GO. Throwaway namespace,
deleted afterwards. Manifest: `out/p9/kata-nb.yaml` (local, not tracked); the shape is a dashboard-style Notebook
(`opendatahub.io/dashboard` label, `notebooks.opendatahub.io/inject-auth: "true"`, image
`s2i-minimal-notebook:3.5`, 1 Gi gp3 RWO PVC at `/opt/app-root/src`) plus:

```yaml
spec:
  template:
    spec:
      runtimeClassName: kata
      tolerations:
        - {key: kata, operator: Equal, value: "true", effect: NoSchedule}
```

The toleration matches the Kata node's `kata=true:NoSchedule` taint. No nodeSelector is needed: the `kata`
RuntimeClass carries its own `scheduling.nodeSelector`, and admission adds its `overhead` (250m CPU, 350Mi).

## Results

| Step | `runtimeClassName` | Toleration | Pod | Notes |
|---|---|---|---|---|
| Create (controller + webhooks) | Kept on Notebook and StatefulSet | Kept | Ready in ~45 s on the Kata node | `kube-rbac-proxy` sidecar injected; SCC `restricted-v2`; HTTPRoute created to the proxy |
| Inside the pod | — | — | — | Root and home mounted as `virtiofs`; DMI "Red Hat KVM"; guest sees 3 CPUs / ~4 GiB (node has 8 CPUs): it runs in a Kata VM |
| Jupyter API | — | — | — | `200` from inside the pod; `302` (to login) through the dashboard route without a token, so the auth proxy is in the path |
| PVC | — | — | — | RWO gp3 PVC writable over virtiofs; data survived every step below |
| Pod delete (restart) | Kept | Kept | New pod Ready in ~35 s | Data intact |
| Stop/start (`kubeflow-resource-stopped` annotation, as the dashboard does) | Kept | Kept | Stopped in ~10 s, Ready ~30 s after start | Data intact |
| Spec edit (memory limit 2Gi → 3Gi, as a dashboard edit would) | Kept | Kept | Rolled, Ready ~25 s | Guest memory grew accordingly |
| Hardware profile annotation (`default-profile`) | Kept | Kept | Ready | `default-profile` sets no scheduling, so this does **not** show what a profile with its own tolerations/nodeSelector does |

## Conclusions

- **[live]** On RHOAI 3.5.2, the notebook controller and webhooks keep `spec.template.spec.runtimeClassName` and a
  user toleration through create, restart, stop/start and spec edits. Jupyter, the RWO PVC, `kube-rbac-proxy`
  and the dashboard route all work in the Kata VM under `restricted-v2`.
- **[live]** The toleration must be in the Notebook pod template (or come from a hardware profile); the
  RuntimeClass supplies the node selector.
- **[inferred]** The dashboard UI has no field for `runtimeClassName`, so it must be set on the Notebook CR
  (GitOps or `oc patch`). Whether a dashboard *save* of the workbench rewrites the pod template and drops it is
  not tested (no browser in this run).

## Not tested

- A hardware profile that sets its own tolerations or nodeSelector (would need a new HardwareProfile in
  `redhat-ods-applications`, outside this run's scope). The question is whether the webhook replaces or merges the
  pod template's tolerations.
- Saving the workbench from the dashboard UI.
- A runc baseline for start time on the same node, and peer pods (`kata-remote`).
- Code-server image (only Jupyter minimal was run).
