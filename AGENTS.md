# rhoai-workbench-openshell: plan and working rules

Git repo created 2026-12-18, published at `github.com/dmc5179/rhoai-workbench-openshell`. This file is the plan of record: update the
status table and the decision log as work lands. `CLAUDE.md` imports this file.

## Goal

Make RHOAI 3.6 workbenches (Jupyter and code-server, MLflow-integrated) work with OpenShell, Agent Sandbox and Kata:

1. **Workbench as the external agent** (main track): the agent loop and notebook kernel run in the workbench;
   risky actions (generated code, shell, file writes, fetches) run in an OpenShell sandbox under policy.
2. **Workbench under Kata**: find out whether a workbench pod can run with a Kata RuntimeClass, and what the
   notebook controller, webhooks, hardware profiles and dashboard do to it.
3. **Workbench inside Agent Sandbox**: evaluate only; likely a non-goal because it loses RHOAI integration.
4. **Configurable storage** for workbench, sandbox and shared data.

This repo is a **client** layer. It builds on:

| Layer | Repo | What this repo takes from it |
|---|---|---|
| Platform | `~/workspace/redhat-research/openshell-openshift/repo` (public `dmc5179/openshell-openshift`) | Gateway, Keycloak clients, CA, NetworkPolicy, Kata RuntimeClass, validation |
| Workload | `~/workspace/openshell-agent-deploy` | Sandbox images, MaaS provider, sandbox policies, storage profiles |
| Workbench client (this repo) | `~/workspace/rhoai-workbench-openshell` | Workbench image or runtime, client library, auth flow, notebooks, Notebook CR manifests, tests |

Pin both upstream repos by commit in `config/deps.lock`. Change them in place rather than copying their files.

## What the official docs support (RHOAI 3.6.0)

Sources: `docs/research/rhoai36-openshell-doc-facts.md` and `docs/research/rhoai36-workbench-doc-facts.md`
(extracted from docs.redhat.com, RHOAI 3.6, fetched 2026-12-18; OKP had no 3.6 OpenShell content), and the
agent-sandbox session's findings
`~/workspace/redhat-research/redhat-agent-sandbox/workbench-openshell-storage-findings.md`.

Documented:
- "An agent can run entirely inside a sandbox, or an external agent can use OpenShell to run selected code inside a
  sandbox. Only the code that runs inside the sandbox is subject to the sandbox controls." ("About OpenShell for
  agent workloads"). This is the **only** doc basis for track 1; applying it to workbenches is our inference.
- OpenShell is Technology Preview; chart and CLI 0.1.3; one gateway per namespace; the OpenShell dashboard is
  separate from the OpenShift AI dashboard; Kata with OpenShell is experimental.
- CLI sign-in: Authorization Code + PKCE from a browser that can reach the issuer. Non-interactive, service and
  device flows: not stated.
- MLflow: the `opendatahub.io/mlflow-instance` annotation on the Notebook makes a webhook inject
  `MLFLOW_TRACKING_URI`, `MLFLOW_K8S_INTEGRATION=true`, `MLFLOW_TRACKING_AUTH=kubernetes-namespaced`; a RoleBinding
  `<notebook>-mlflow` grants the workbench service account access ("MLflow workbench integration").
  Agent traces appear under Observe & monitor > Agent traces ("Agent trace inspection with MLflow").
- MaaS from a notebook: list models at `<MAAS_BASE>/maas-api/v1/models`, call `<MODEL_URL>/v1/completions` with
  `Authorization: Bearer <API key>` ("Test MaaS models in a notebook").
- Workbench storage: RWO is the default; RWX can be attached to many workbenches; storage classes and access modes
  are enabled by the RHOAI admin; the storage class can't be changed on existing storage ("Configuring cluster
  storage", "Managing storage classes").
- Secrets reach workbenches as env vars (`env[].secretKeyRef` or connection `envFrom`); changes need a restart.

Not documented anywhere (so: lab only, not supported): workbenches with OpenShell, workbench `runtimeClassName` or
Kata, workbenches in Agent Sandbox, an OpenShell Python SDK in RHOAI. RHOAI uses OSC only for confidential model
serving.

Upstream-only:
- Python SDK `openshell` (NVIDIA/OpenShell `docs/sdk/python.mdx` at v0.1.3): "manage sandboxes from applications,
  notebooks, and automation"; `SandboxClient.create / wait_ready / exec / delete`, `create_session()`;
  `ClientCredentialsAuth` for service automation; `from_active_cluster()` reuses CLI token state.
- Driver config (`allowDriverConfig`) can mount an existing labelled PVC at `/sandbox`; the RHOAI installer
  rejects it (platform `installer/install.py:72-90`).

## Track 1: workbench as the external agent

How it fits together:

```
workbench pod (data science project)            gateway namespace
  notebook / agent loop ──MaaS (API key)──► MaaS
  wb-openshell client ──gRPC/TLS via Route──► OpenShell gateway ──► Sandbox pod (policy, PVC, optional Kata)
  MLflow tracing (SA token) ──► RHOAI MLflow
```

Design decisions (recorded 2026-12-30 from what P3-P15 built and tested; W4, W5 and W7 still have open parts):

| ID | Decision | Options | Recommendation | Status |
|---|---|---|---|---|
| W1 | Sign-in from a pod | See `docs/auth-design.md` (O1-O7) | O2: per-project Keycloak client authenticated with the workbench Kubernetes SA token (RHBK 26.6 "Signed JWT - Federated"); O3 access-token paste for per-user labs | decided: O2, live-tested in P6 and P13-P15; O3 kept for per-user labs |
| W2 | Client | Upstream Python SDK vs CLI in the image vs a thin gRPC client | SDK, pinned to the gateway version (0.1.3); CLI as fallback for SSH/port-forward | decided: SDK `openshell==0.1.3` behind `wb_openshell` (`python/wb_openshell/_sdk_adapter.py`); used live in P6, P13-P15. The CLI is not in the workbench images; admins use it outside the workbench |
| W3 | Where the client comes from | Custom workbench image (ImageStream in `redhat-ods-applications`) vs `pip install` at runtime | Custom image layered on the RHOAI Jupyter and code-server images; air-gap friendly | decided: custom images (P4, `docs/images.md`) with pinned wheels for air gap (`python/requirements-airgap.txt`, `docs/air-gapped.md`); `pip install` from the wheel set is the lab fallback |
| W4 | Gateway placement | Gateway in each data science project vs one shared gateway namespace; gateway `workspace_mode` `shared` (all sandboxes in one namespace) vs `operator` (sandboxes in pre-existing namespaces such as the project) | Shared gateway first; evaluate `operator` mode for per-project sandbox namespaces and PVC sharing (upstream `openshell-driver-kubernetes/src/config.rs:99-120`; review F15) | interim: one gateway in its own namespace, `workspace_mode` `shared`, workbenches in their projects (all live tests). Still open (Dan, 2026-12-19): per-project placement and `operator` mode, to be decided with P8 |
| W5 | Workspace mapping | One OpenShell workspace per project, per user, or per notebook | Per project, members from project RBAC | decided: one workspace per project; the workbench's Keycloak service user is added as `user` (`scripts/gateway-workspace-member.sh`). Not built: syncing members from project RBAC (manual for now) |
| W6 | Who calls MaaS | Agent loop in the workbench calls MaaS directly (doc-supported) vs only sandboxed code uses an OpenShell provider | Both: loop calls MaaS with the project's key; sandbox code uses the gateway provider | decided: both. Sandbox code through the gateway `maas` provider is live-tested (P6, P13: placeholder only in the sandbox, HTTP 200). The loop's direct call is the LangGraph example (`docs/langgraph-example.md`); not yet run live |
| W7 | Data in and out of the sandbox | exec with stdin/stdout, SDK file upload if present, shared S3 connection, shared RWX PVC (same namespace + driver config only) | exec/upload first; S3 for large data | decided for small data: exec with stdin/stdout, output capped by `SandboxRunner` (`python/wb_openshell/client.py`). Upload, S3 and shared PVC wait for P8 |
| W8 | Tool wrapping | Plain Python helper, LangChain/LangGraph tool, MCP server in the workbench | Helper library plus one LangGraph example | decided: helper library plus `langchain_tool()` (`python/wb_openshell/tools.py`) and one LangGraph example (`examples/langgraph_agent.py`); no MCP server |

## Track 2: workbench under Kata (lab only)

Questions to answer live: does `spec.template.spec.runtimeClassName` on a Notebook survive the notebook controller,
the mutating webhooks, hardware-profile application, dashboard edits and restarts? Do Jupyter and code-server
work in the Kata VM (filesystem, RWO PVC, `oauth-proxy`/kube-rbac-proxy sidecars, Route)? How does the Kata node
taint get a toleration (hardware profile vs pod template)? What does it cost (pod overhead, start time)?

## Track 3: workbench inside Agent Sandbox (evaluate)

A Sandbox running a workbench image loses the dashboard tile, MLflow webhook, Route and auth proxy, and Notebook
lifecycle. Write a short evaluation and close it unless a use case appears ("headless workbench" for batch agents).
Evaluated 2026-12-18 (`docs/agent-sandbox-workbench-eval.md`): closed as a non-goal.

## Storage (configurable)

| Data | Default | Configurable options | Limits |
|---|---|---|---|
| Workbench home | RWO PVC from the RHOAI default class | Any RHOAI-enabled class; RWX if the admin enables it | Class can't change after creation (docs) |
| Extra workbench storage | none | Cluster storage RWO or RWX, custom mount path | RWX needs a file class (EFS, ODF CephFS) |
| Sandbox workspace | PVC per sandbox, gateway-wide class and size | Pick class and size per gateway (workload repo storage profiles) | No emptyDir or existing PVC through the RHOAI installer |
| Shared workbench ↔ sandbox | none | Shared S3 connection; shared RWX PVC only when the gateway runs in the project namespace and driver config is allowed (upstream chart, unsupported) | PVCs are namespace-scoped; RWO gp3 can't be shared across nodes |
| Ephemeral scratch | container filesystem | Notebook pod `emptyDir` (if the controller keeps it) | Untested; packages installed at runtime are lost on restart (docs) |

## Live-test gotchas (from agent-sandbox, 2026-12-19)

Full list with citations: `~/workspace/redhat-research/redhat-agent-sandbox/live-test-gotchas-for-rhoai-workbench.md`
(section G is the workbench test). The items that change our phases:
- **P6:** keep the federated-JWT projected token in the Notebook pod only; the OpenShell driver rejects a projected
  service account token in the sandbox workload pod. The resulting Keycloak service user also needs workspace
  membership and the user role (`scripts/gateway-workspace-member.sh`). The `aud` and RHBK support questions are
  already answered from Keycloak 26.6.9 source and the RHBK 26.6 guide (`docs/manifests.md`).
- **P6 denied egress:** a rule covers child processes of a listed binary, so run the negative probe as its own
  `exec` with a binary not in the rule.
- **P6 MaaS:** use the public MaaS hostname; the in-cluster maas-api Service is blocked by its NetworkPolicies.
- **P8:** the OpenShell workspace PVC is hard-coded ReadWriteOnce; an RWX class through the RHOAI installer shares
  nothing. Suspended stays True after resume; assert on Ready.

## Work plan

Status values: todo, doing, done, blocked, dropped. Cluster phases need Dan's typed approval **and** a GO from the
rhoai-maas session (see "Cluster rules").

| Phase | Work | Acceptance check | Cluster | Status |
|---|---|---|---|---|
| P0 | Create the repo, AGENTS.md, CLAUDE.md, research extracts | Files exist; scrub grep clean | no | done |
| P1 | Pin deps (`config/deps.lock`); read the upstream SDK at v0.1.3 and v0.1.7: auth classes, exec, file transfer, session reuse, TLS options | `docs/sdk-notes.md` with file:line at pinned tags | no | done |
| P2 | Auth design (W1): threat model per option, Keycloak client definitions, token lifetime and storage in the workbench | `docs/auth-design.md`; opencode adversarial review findings closed | no | done (review folded in; live prototype is P6) |
| P3 | Client library `wb_openshell` (W2, W8): create/reuse sandbox, run code, fetch results, cleanup, MLflow spans around each sandbox call | Unit tests with a fake gateway pass; `ruff`/`pytest` clean | no | done |
| P4 | Workbench images (W3): Jupyter and code-server layered with SDK, CA trust for the gateway, pinned versions | `podman build`; image imports `openshell`; no secrets baked in | no | done |
| P5 | Manifests: Notebook CRs (with MLflow annotation), ImageStreams, NetworkPolicy from the project to the gateway Route, Secrets templates, Keycloak client | yamllint; server-side dry run | dry run | done (server dry run PASS 2026-12-19) |
| P6 | Live: workbench creates a sandbox in a test workspace, runs code, gets output; denied egress inside the sandbox is blocked; MaaS call from the loop works | Notebook run log saved; sandbox and PVC removed after | yes | done (live PASS 2026-12-23 with CA workaround; `docs/live-results-2026-12-23.md`; findings 3 and 7 closed by P14 and P13 on 2026-12-28) |
| P7 | Live: MLflow trace of an agent run that spans workbench and sandbox | Trace visible under Agent traces | yes | todo |
| P8 | Live: storage matrix (workbench RWO/RWX, sandbox profiles, S3 sharing; same-namespace gateway variant) | Results table | yes | todo |
| P9 | Live, lab only: Notebook with `runtimeClassName` (Track 2) in a throwaway project on the Kata node | Behaviour table: kept, stripped or overwritten at each step | yes (Kata node) | done (`docs/kata-notebook-results.md`) |
| P10 | Track 3 evaluation write-up | `docs/agent-sandbox-workbench-eval.md` | no | done |
| P11 | Air-gapped notes: mirror images and SDK wheels; reuse the gallery and pypi-mirror work in `~/workspace/redhat-research/rhoai-airgap-extension-gallery` | Install from mirror with egress blocked | yes | todo |
| P12 | Docs, security review of the whole flow, publishing decision | Review closed; Dan approves publishing | no | todo |
| P13 | Library: `SandboxRunner` takes an optional `SandboxSpec` (providers, network policy with enforcement and access preset, environment) so the MaaS call needs no direct SDK code (live 2026-12-23 finding 7) | Unit tests; live MaaS call through the library | yes (live) | done (live 2026-12-28: MaaS call through `from_env(spec=...)`, placeholder only, HTTP 200; sandbox deleted) |
| P14 | Python in sandboxes: `run(code=...)` needs an image with `python3` (the default RHOAI sandbox image has none); workload template or own image, and notebook 01 fails visibly on a non-zero exit (finding 3) | Unit tests; notebook prints 45 live | yes (live) | done (live 2026-12-28: ubi9/ubi template prints 45; ubi9/python-312 fails under the default FS policy) |
| P15 | Notebook egress NetworkPolicy shipped in manifests; prefer the in-cluster router service (`router-internal-default.openshift-ingress.svc`, gateway hostname kept for TLS) over load-balancer IP blocks (finding 6) | kubeconform; live token exchange and sandbox run with egress locked down | yes (live) | live 2026-12-28: router path FAILS where the router requires PROXY protocol (AWS Classic LB); ipBlock overlay used. 2026-12-30: gateway-Service path designed, not built (`docs/design/p15-gateway-service-egress.md`, unapplied overlay `manifests/notebook-egress/overlays/gateway-service`) |

## Out of scope

Installing OpenShell, operators or Keycloak (platform repo). Building agent sandbox images and policies (workload
repo). Support claims: none of these combinations is documented by Red Hat.

## Cluster rules (shared RHOAI MaaS cluster)

- Never change cluster power state. Ask the **rhoai-maas** session for a GO before any cluster change; name every
  throwaway namespace or project before creating it; send START and DONE notes with verification.
- Set `KUBECONFIG` inline on every `oc`/`helm` call; the shell default points at an expired cluster. Every `helm`
  call needs an explicit `-n`.
- Don't touch: other teams' gateways (`openshell-agy` and its namespaces), `secagent`, `stackrox`, `rhacs-operator`,
  the DSCI, the shared Gateway, `OdhDashboardConfig`, existing workbenches, the Kata and GPU nodes outside an
  approved batch.
- Never approve InstallPlans. Pin the OpenShell CLI with `-g <gateway>`; re-select the previous gateway after login.
- Never run commands that open a browser; give Dan the URL.

## Secrets and publishing

- Never print secrets, tokens, passwords or API keys, and never read Secret data. Keep secrets in gitignored
  `secrets/` with mode 0600. Never bake credentials into images or notebooks; clear notebook outputs before commit.
- No real hostnames, IPs, cluster IDs, user names or internal Jira keys in tracked files. Scan with grep and
  gitleaks before any push.
- Commit or push only when Dan asks. Nothing goes to GitHub, Jira or customer docs without Dan's typed approval.

## Conventions

- YAML passes `yamllint -d "{extends: default, rules: {line-length: disable}}"`; shell passes `bash -n` and
  shellcheck; Python passes `ruff` and `pytest`.
- Red Hat docs: OKP first, then docs.redhat.com with plain `curl` (say which). Cite doc page and section, or
  upstream file:line at a pinned tag. Label claims documented, upstream or inferred.
- Security-boundary work (auth, policy, credential handling) gets an adversarial review by an opencode worker,
  not Codex.

## Decision log

- 2026-12-18: Repo created as a local git repo (Dan), separate from the platform and workload repos. Plan drafted
  from RHOAI 3.6 docs and the agent-sandbox findings.
- 2026-12-18: P1 done (`config/deps.lock`, `docs/sdk-notes.md`): SDK accepts a per-RPC bearer callable, so the
  O2 client assertion is handled in our library; SDK OAuth calls need the CA in system trust.
- 2026-12-18: P2 done: `docs/auth-design.md` recommends O2 (RHBK 26.6 Kubernetes SA client authentication);
  opencode adversarial review `docs/reviews/auth-design-review.md` found no blockers; High findings (gateway
  audience reuse, missing SA-subject binding, shared provider credentials, token audience) became invariants
  and negative tests.
- 2026-12-18: P3 done: `python/wb_openshell` (O2 Kubernetes SA token provider, O3 access-token-only provider,
  `SandboxRunner` with template allowlist, output cap and deadlines, optional MLflow spans without content or
  tokens), 24 offline tests; `openshell==0.1.3` installs from PyPI. Env contract in `docs/client-library.md`.
- 2026-12-18: P5 done offline: Notebook overlays (Jupyter, code-server, O3 static), projected SA token with the
  realm issuer as the only audience and 600 s expiry, ImageStream templates, gateway-namespace NetworkPolicy,
  Keycloak IdP and client templates (three Admin REST field names marked UNVERIFIED), dry-run scripts.
  The cluster runs RHOAI 3.5.2 and RHBK 26.6.9 (`docs/research/cluster-readonly/`).
- 2026-12-18: P4 done: Jupyter minimal CPU and code-server images on RHOAI 3.5 bases (digest ARG; substitute 3.6
  bases when available) with wb-openshell 0.1.0 and openshell 0.1.3; base user and entrypoint kept; ~30 MiB added;
  grype finds 0 vulnerabilities added by our layers. Local tags only, not pushed (`docs/images.md`).
- 2026-12-18: The three Keycloak Admin REST names in `keycloak/client-openshell-wb.json.tmpl` are verified against
  Keycloak source at tags 26.6.9 and 26.6.9-redhat2 (`federated-jwt`, `jwt.credential.issuer` = IdP alias,
  `jwt.credential.sub`). The source also shows the assertion audience must be exactly the realm issuer URL and the
  Kubernetes IdP accepts assertions up to 3600 s and permits reuse (`docs/manifests.md`).
- 2026-12-18: P10 done (`docs/agent-sandbox-workbench-eval.md`). Track 3 closed as a non-goal: a Sandbox-hosted
  workbench loses the dashboard, per-user auth proxy, CA/MLflow/connection injection and culling; Kata and
  NetworkPolicy are available to a Notebook directly (Track 2). Read-only `oc explain` shows the cluster's Agent
  Sandbox 0.9.0 (v1beta1) lacks `persistentVolumeClaimRetentionPolicy`, `volumeClaimTemplatesPolicy` and
  claim-level `volumeClaimTemplates`. Reopen only for a warm-pool latency use case.
- 2026-12-19: Dan: keep the gateways separate. The workbench live tests (P6-P8) get their own test gateway namespace,
  not the agent repo's P5 test gateway. W4 (shared vs per-project placement within this repo) stays open.
- 2026-12-19: P5 server dry run PASS (7 objects in a throwaway project). P9 PASS (`docs/kata-notebook-results.md`):
  on RHOAI 3.5.2 the notebook controller and webhooks keep `runtimeClassName: kata` and a user toleration through
  create, restart, stop/start and edits; Jupyter, RWO PVC, kube-rbac-proxy and the route work in the Kata VM under
  restricted-v2. Not tested: a hardware profile with its own tolerations; a dashboard UI save.
- 2026-12-28: P13-P15 local implementation done: validated sandbox specs and Python-template failures, notebook
  egress policy plus internal-router authority routing, and notebook/docs updates. Offline tests pass; live gateway,
  token exchange, MaaS, Python-template, and locked-down egress checks remain pending.
- 2026-12-28 (later): live P13 and P14 passed and closed findings 3 and 7; P15's internal-router path failed
  (PROXY protocol), so the lab uses the ipBlock overlay.
- 2026-12-30: W1-W8 recorded from what was built and tested (table above); W4 per-project placement, W5 RBAC
  member sync and W7 upload/S3 stay open. W8: LangGraph example `examples/langgraph_agent.py` with optional extra
  `wb-openshell[langgraph]` and an offline test (`docs/langgraph-example.md`); not run live. P15: gateway-Service
  egress designed, not built (`docs/design/p15-gateway-service-egress.md`): dial the gateway Service with the
  route host kept as TLS authority (already supported by `_sdk_adapter.py`), token exchange through an HTTPS
  Keycloak Service with RHBK `backchannelDynamic` (a shared-Keycloak change), and split
  `OPENSHELL_TOKEN_CONNECT_ADDRESS` from the gateway address. Open gap: the overlay also cuts the notebook's route
  to MLflow and to the public MaaS host.
