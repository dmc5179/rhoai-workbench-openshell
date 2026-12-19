# Track 3: running a workbench inside Agent Sandbox (evaluation)

Status: evaluation complete, 2026-12-18. **Recommendation: close Track 3 as a non-goal.** Reopen only for a
concrete headless use case that RHOAI pipelines or plain Jobs can't serve (see "When to reopen").

Question: instead of a `Notebook` CR, could a Red Hat build of Agent Sandbox `Sandbox` (or a `SandboxClaim` from
a warm pool) run an RHOAI workbench image, and would that be worth it?

Labels:
- **[doc]** official Red Hat documentation (OSC 1.13 "Deploying Red Hat build of Agent Sandbox" (AS guide) from
  OKP; RHOAI 3.6 docs from docs.redhat.com)
- **[upstream]** upstream source at a pinned tag (`kubernetes-sigs/agent-sandbox` v1.0.15; `NVIDIA/OpenShell`
  v0.1.3), as cited in the agent-sandbox session's findings
- **[live]** read-only `oc get` / `oc explain` on the shared test cluster, 2026-12-18 (no changes made)
- **[inferred]** reasoning, not stated in any source

Sources: `redhat-research/redhat-agent-sandbox/workbench-openshell-storage-findings.md` (the "findings file"),
`docs/research/cluster-readonly/README.md`, the AS guide sections 4.1-4.4.

## 1. What the cluster actually has

- **[live]** Operator `agent-sandbox-operator.v0.9.0`. CRDs `sandboxes.agents.x-k8s.io` (served and stored
  version **v1beta1**), and `sandboxtemplates`, `sandboxclaims`, `sandboxwarmpools` in
  `extensions.agents.x-k8s.io`.
- **[live]** `oc explain` field lists in 0.9.0:

| Kind | `spec` fields |
|---|---|
| Sandbox | `podTemplate` (required), `volumeClaimTemplates`, `operatingMode` (`Running`/`Suspended`), `shutdownPolicy` (`Delete`/`Retain`), `shutdownTime`, `service` |
| SandboxTemplate | `podTemplate` (required), `volumeClaimTemplates`, `networkPolicy` (`ingress`/`egress`), `networkPolicyManagement` (`Managed`/`Unmanaged`), `envVarsInjectionPolicy`, `service` |
| SandboxClaim | `warmPoolRef` (required), `lifecycle` (`shutdownPolicy` `Delete`/`DeleteForeground`/`Retain`, `shutdownTime`, `ttlSecondsAfterFinished`), `env`, `additionalPodMetadata` |
| SandboxWarmPool | `replicas`, `sandboxTemplateRef`, `updateStrategy` |

- **[live] Differences from upstream v1.0.15**, which the findings file marked † as unverified:
  - No `Sandbox.spec.persistentVolumeClaimRetentionPolicy`. "Keep data after delete" is `shutdownPolicy: Retain`
    only.
  - No `SandboxTemplate.spec.volumeClaimTemplatesPolicy`.
  - No `SandboxClaim.spec.volumeClaimTemplates`. A claim can't add storage; storage comes only from the template.
- **[upstream, inferred]** OpenShell's Kubernetes driver itself creates Agent Sandbox `Sandbox` objects (it injects
  a `volumeClaimTemplates` entry for `/sandbox`; findings file 3c). So Agent Sandbox is already present wherever
  OpenShell runs; Track 3 would add a second, direct consumer of it.

## 2. What a Sandbox-hosted workbench loses

A dashboard-created workbench is a `Notebook` CR that the RHOAI notebook controller and webhooks turn into a
StatefulSet, Service, Route and sidecar. A Sandbox gets none of that.

| Capability | Notebook CR | Sandbox CR | Evidence |
|---|---|---|---|
| Dashboard tile, start/stop, image picker, hardware profile | Yes (label `opendatahub.io/dashboard`, annotation `notebooks.opendatahub.io/last-image-selection`) | No; the dashboard lists Notebooks only | [doc] RHOAI "Create a workbench by using the Notebook CRD"; [live] notebook shape |
| Per-user auth in front of the IDE | `kube-rbac-proxy` sidecar injected via `notebooks.opendatahub.io/inject-auth`; Route to the proxy | None. The AS router routes by `X-Sandbox-ID`/`-Port`/`-Namespace` headers and has only "optional token authentication" | [live] notebook shape; [doc] AS guide 4.3 |
| Browser access | Route per workbench | One router Route for all sandboxes; a browser can't add the routing headers, so an IDE needs a header-injecting proxy or `oc port-forward` | [doc] AS guide 4.3-4.4; [inferred] |
| Trusted CA bundle, `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `PIP_CERT` | Injected | Must be added by hand to `podTemplate` | [live] notebook shape |
| MLflow, pipelines, connections (env from Secrets, `NB_PREFIX`) | Webhook and dashboard inject them | By hand; nothing re-injects after an image or config change | [live] notebook shape env names; [inferred] |
| Pod service account named after the workbench | Yes (the identity design O2 keys on it) | Whatever `podTemplate.serviceAccountName` says | [live]; `docs/auth-design.md` |
| Idle culling | Notebook controller culler | `shutdownTime` (wall-clock) or `operatingMode: Suspended` set by something else; no activity-based culling | [doc] AS guide 4.1; [inferred] |
| Hardware profiles, accelerator selection | Dashboard applies them | Hand-written resources, node selectors, tolerations | [inferred] |
| Support | RHOAI supported (GA) | Agent Sandbox is Technology Preview; a workbench image in a Sandbox is an unsupported combination | [doc] AS guide preface |

## 3. What it gains

| Capability | Detail | Evidence |
|---|---|---|
| Warm pools | `SandboxWarmPool` keeps N pre-started pods; a `SandboxClaim` takes one. Fast start, but only with the template's storage; idle warm pods with EBS PVCs each hold an attachment (about 26 per m6i node) | [doc] AS guide; [live] 0.9.0 fields; findings file 3b |
| Pause/resume with state | `operatingMode: Suspended` scales the pod to zero and keeps PVC and Service; resume took 11 s | [live] agent-sandbox T5 (findings file 3b) |
| Expiry policy | `shutdownTime` plus `shutdownPolicy: Retain` keeps the CR and PVC after expiry | [doc] AS guide 4.1; [live] C2 |
| Kata | `podTemplate.spec.runtimeClassName` is a documented field | [doc] AS guide 4.2 |
| Managed NetworkPolicy | `SandboxTemplate.networkPolicy` with `networkPolicyManagement: Managed` | [live] 0.9.0 fields |

Most of these are reachable for a Notebook anyway:
- **[inferred]** Stop/start already keeps the workbench PVC (Notebook stop annotation). Suspended-with-state adds
  little for an interactive IDE.
- **[inferred]** Kata for a Notebook is Track 2 (`spec.template.spec.runtimeClassName`), which keeps the dashboard,
  auth proxy and lifecycle. If Kata isolation is the goal, Track 2 is the cheaper path.
- **[inferred]** NetworkPolicy can be applied to a Notebook's namespace or pod labels directly.

The one gain without a Notebook equivalent is warm-pool start latency.

## 4. Storage options in a Sandbox

All per the findings file section 3a/3f, re-checked against the 0.9.0 fields above.

| Need | How in a Sandbox | Notes |
|---|---|---|
| Per-workbench home PVC | `volumeClaimTemplates` in the Sandbox or SandboxTemplate; PVC named `<template>-<sandbox>` | [upstream] immutable after creation; [live] T2, C2 |
| Ephemeral scratch | `emptyDir` plus `ephemeral-storage` limits in `podTemplate` | [upstream] |
| Existing PVC (e.g. a workbench's PVC) | `podTemplate.spec.volumes[].persistentVolumeClaim.claimName` | [live] C2; same-namespace only; RWO gp3 can't be shared with a running workbench on another node |
| Keep data after the Sandbox is gone | `shutdownPolicy: Retain` (CR kept), or a pre-created PVC | [live] C2; **no** `whenDeleted: Retain` in 0.9.0 [live] |
| Storage for warm-pool claims | Only from the SandboxTemplate | [live] 0.9.0 claim has no `volumeClaimTemplates` |

## 5. Security

- **[inferred]** A Sandbox pod is an ordinary pod for admission: it runs under the namespace's SCC
  (`restricted-v2` for a normal user), the same as a Notebook pod. RHOAI workbench images already run with an
  arbitrary UID, so no SCC change is expected. Not tested.
- **[doc, inferred]** The real gap is the missing per-user auth proxy. Exposing JupyterLab or code-server
  through the AS router with a shared token (or no token) gives anyone with the URL and token a shell as the pod's
  service account. A Sandbox-hosted IDE must stay cluster-internal (port-forward) or get its own proxy.
- **[inferred]** Kata (`runtimeClassName`) isolates the kernel, not the IDE's credentials: tokens and connection
  Secrets mounted into the pod are as exposed as in a runc workbench.
- **[inferred]** This is a different trust model from Track 1, where the workbench stays a normal Notebook and only
  untrusted code goes to an OpenShell sandbox with its policy and egress controls. Running the whole workbench in
  a Sandbox does not give the agent-generated code any isolation from the notebook's own credentials.

## 6. The "headless workbench" use case

The idea: a batch agent (or papermill-style run) uses the workbench image as its runtime, claims a warm Sandbox,
runs, and is deleted or suspended.

- **[inferred]** What it needs: image, env, CA bundle, a PVC or S3 connection, `shutdownTime`/
  `ttlSecondsAfterFinished`. No IDE, so the lost dashboard/auth/Route features don't matter.
- **[inferred]** What already covers it in RHOAI: data science pipelines (Elyra runs notebooks as pipeline steps
  with the same images), and plain Kubernetes Jobs. Both are supported; Agent Sandbox is Technology Preview.
- **[inferred]** What Agent Sandbox adds over a Job: warm start, suspend/resume, and a stable hostname/Service.
  Those matter for long-lived stateful agents, which is the agent repo's territory
  (`openshell-agent-deploy`), not the workbench repo's.

## 7. Recommendation

1. **Close Track 3 as a non-goal** for this repo. A workbench in a Sandbox loses the dashboard, per-user auth,
   CA/MLflow/connection injection and culling, and the main gains (Kata, NetworkPolicy, stop-with-PVC) are
   available to a Notebook directly (Track 2) or don't apply to an interactive IDE.
2. **Do not expose a Sandbox-hosted IDE through the AS router.** If anyone experiments, use `oc port-forward` only.
3. Headless batch on workbench images: use pipelines or Jobs. Long-lived stateful agents belong in
   `openshell-agent-deploy`.

### When to reopen

Reopen with a short live test (Dan's approval plus a GO from rhoai-maas, throwaway `as-test-*` namespace) only if
a use case needs **warm-pool start latency for workbench-image runtimes** that pipelines or Jobs can't meet. The
test would be: a SandboxTemplate with the Jupyter minimal image (`images/jupyter`), CA bundle mount, a
`volumeClaimTemplates` home, `NB_PREFIX` set; a 1-replica warm pool; a claim; measure claim-to-ready, check
`restricted-v2` admission, run a notebook headless, suspend/resume, then delete and confirm the PVC is collected.

## Open items (not tested by anyone)

- A workbench image admitted and started as a Sandbox under `restricted-v2`.
- JupyterLab behaviour without `NB_PREFIX`/the controller's base URL wiring.
- Warm-pool claim latency for a ~1-2 GB workbench image versus a cold Notebook start.
