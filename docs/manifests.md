# P5 offline manifests

These files are templates for the lab-only RHOAI workbench/OpenShell integration. They are validated offline and
have not been applied to a cluster or imported into Red Hat build of Keycloak (RHBK). Replace every angle-bracket
placeholder before use. The workbench/OpenShell combination remains an inference, not a documented Red Hat
support statement.

## Pieces and privileges

| Piece | Purpose | Required privilege |
|---|---|---|
| `manifests/base` and workbench overlays | Notebook, home PVC, client settings, gateway CA, and O2 projected token | Data science project editor |
| `manifests/overlays/auth-static` | O3 lab-only access-token Secret reference; contains no token | Project editor; single-user lab only |
| `manifests/imagestreams` | Dashboard-visible custom Jupyter and code-server images | Cluster admin for `redhat-ods-applications` |
| Project namespace label | Allows the project through the gateway ingress policy | Project/namespace administrator |
| `manifests/gateway-networkpolicy` | Adds workbench and OpenShift router ingress on only the gateway gRPC port | Gateway namespace administrator |
| `keycloak/kubernetes-idp.json` | Pins the captured cluster issuer to one Kubernetes IdP | Keycloak realm administrator |
| `keycloak/client-openshell-wb.json.tmpl` | Per-project O2 client, SA-subject binding, and one gateway audience | Keycloak realm administrator |
| `scripts/gateway-workspace-member.sh` | Prints the project-identity workspace membership command | OpenShell gateway administrator |

The gateway policy complements the platform repository's SR-07 policy; it does not replace it. Read the actual
gateway pod labels with `oc get pod -n <gateway-ns> --show-labels`, then replace the selector and named gRPC port.
Label each approved client project `openshell.io/workbench-client=true`. Route traffic also needs the separate
router namespace rule included in the policy.

RHOAI creates a service account with the Notebook name and selects it when it creates the Pod; the Notebook
template therefore does not set `serviceAccountName`. The dedicated assertion token is mounted at
`/var/run/secrets/openshell/token`, has only `<realm-issuer-url>` as its audience, and expires after 600 seconds.
`automountServiceAccountToken` is deliberately unset, so RHOAI/Kubernetes is still expected to mount the normal
Kubernetes API token at `/var/run/secrets/kubernetes.io/serviceaccount`. Verify that live in P6; the client must
never use that default token for RHBK.

The RHBK 26.6 Server Administration Guide, section 9.9, **Kubernetes identity providers**, documents the IdP
issuer, the Signed JWT - Federated authenticator, identity-provider alias, federated subject, and the audience-only
projected token. It does not state the Admin REST representation names. Consequently
`clientAuthenticatorType=federated-jwt`, `jwt.credential.issuer`, and `jwt.credential.sub` are marked
`UNVERIFIED` in the template; they are inferred from upstream Keycloak 26.6 source and must be checked against an
export from the target RHBK 26.6 realm before import. The issuer is pinned to the captured
`https://kubernetes.default.svc`, rather than relying on RHBK's default.

## Order of operations

1. A cluster admin imports the digest-pinned custom images and creates the two ImageStreams in
   `redhat-ods-applications`.
2. A project administrator replaces placeholders, creates the ConfigMaps/PVC/Notebook, and labels the project
   namespace. Use either the Jupyter or code-server overlay; O3 may be composed separately only for a single-user
   lab after creating `openshell-static-token` out of band with an `access-token` key.
3. A gateway administrator verifies the pod selector and named gRPC port, reconciles this policy with SR-07, and
   applies it in `<gateway-ns>`.
4. A realm administrator verifies RHBK 26.6 and the client-authentication flow, creates the Kubernetes IdP,
   renders the client with `scripts/keycloak-wb-client.sh`, verifies the three `UNVERIFIED` fields, creates the
   client, and adds its service-account user to `/openshell-users` only.
5. A gateway administrator obtains the service-account user's `id` through the RHBK Admin API (without decoding
   or printing a token), then uses the command printed by `scripts/gateway-workspace-member.sh`.
6. P6 performs the approved live positive and negative checks. None are performed in P5.

## Auth-design negative tests

| Finding/test | Check | Runner |
|---|---|---|
| F12/F19 | Another project's SA assertion is rejected by this client | Keycloak realm admin with project test identities |
| F17 | The realm-audience projected token is rejected by the Kubernetes API | Project editor during approved P6 live test |
| F10 | This gateway's access token is rejected by another gateway in the realm | Gateway admins for both test gateways |
| F13 | Service-account user belongs to `/openshell-users` only, never `/openshell-admins` | Keycloak realm admin |
| F7 | Sandbox has no caller token; sandbox JWT cannot list workspaces or create sandboxes | Project editor/workbench tester |
| F4 | Record whether each provider profile exposes real credentials to sandbox code | Provider owner and workbench tester |
| F15 | Do not treat shared-mode workspace namespaces as network isolation | Platform/gateway owner |
| F16 | Verify SR-07 plus this policy blocks non-labelled namespaces and permits the Route | Gateway namespace admin |
| F18 | Confirm project editors are intentionally trusted to act as the workbench identity | Project owner/security reviewer |
| F20 | A token from a cluster with a different pinned issuer is rejected | Keycloak realm admin |

Offline `tests/manifests/run.sh` additionally enforces one non-Kubernetes projected audience, expiration no more
than 3600 seconds, the complete client environment contract, no rendered Secret objects, no explicit Notebook
service account, CRD-schema validation, and clean YAML.
