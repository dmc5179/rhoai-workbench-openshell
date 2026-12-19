1. **Support level and versions**

   - OpenShell is “a Technology Preview feature only” and “not supported with Red Hat production service level agreements (SLAs).” Red Hat “does not recommend using them in production.” (`install-about_openshell_agent_workloads.txt` — “About OpenShell for agent workloads”)
   - The documented OpenShell and gateway chart version is `0.1.3`; the dashboard chart version is `0.1.5`. (`install-openshell_installation_prerequisites.txt` — “Helm chart access checks”)
   - The required CLI is “OpenShell CLI 0.1.3.” (`install-openshell_installation_prerequisites.txt` — “Workstation requirements”)

2. **Topology**

   - “In Red Hat OpenShift AI 3.6, one gateway runs per namespace.” (`install-about_openshell_agent_workloads.txt` — “Gateways, workspaces, and sandboxes”)
   - A workspace is “a logical grouping, managed by the gateway” and “a gateway resource, not an OpenShift namespace.” It contains sandboxes plus “members, model and service providers, and templates.” (`install-about_openshell_agent_workloads.txt` — “Gateways, workspaces, and sandboxes”)
   - A sandbox is “the isolated environment in which a workload runs,” belongs to a workspace, and requires an active gateway. (`install-about_openshell_agent_workloads.txt` — “Gateways, workspaces, and sandboxes”)
   - The gateway “uses the Kubernetes compute driver to manage sandboxes,” while the Agent Sandbox Operator “provisions sandbox workloads.” (`install-openshell_deployment_topology.txt` — “Deployment components”)
   - An agent can run completely in a sandbox, or “an external agent can use OpenShell to run selected code inside a sandbox.” Only that selected code is subject to sandbox controls. (`install-about_openshell_agent_workloads.txt` — “What OpenShell provides”)

3. **Installer settings**

   - Workspace storage uses persistent volume claims and is “separate from PostgreSQL database storage.” The default StorageClass can be used, or an existing class can be selected through `server.workspaceStorageClass` in a gateway Helm values file. (`install-openshell_installation_prerequisites.txt` — “Workspace storage requirements”; `install-configure_and_verify_openshell_installation_settings.txt` — “Procedure”)
   - Workspace volume size: **not stated**.
   - Kata is selected through “a Kubernetes RuntimeClass” so that the workload runs “in a lightweight VM with a guest kernel separate from the host kernel.” No installer field or concrete RuntimeClass value is stated. (`install-openshell_deployment_topology.txt` — “Deployment components”)
   - Image-pull-secret configuration: **not stated**. The docs only say cluster nodes need “access and credentials” to pull images by digest. (`install-openshell_installation_prerequisites.txt` — “Installer and container image requirements”)
   - The release requires gateway, dashboard, supervisor, sandbox runtime, and “default sandbox images from registry.redhat.io.” Exact image references and sandbox-template configuration are **not stated**. (`install-openshell_installation_prerequisites.txt` — “Installer and container image requirements”)
   - Driver configuration details are **not stated**, except that differing Agent Sandbox controller locations can be supplied through `agent_sandbox_namespace` or `agent_sandbox_deployment`. (`install-openshell_installation_prerequisites.txt` — “Cluster readiness checks”)

4. **Prerequisites**

   - The “Red Hat build of Agent Sandbox Operator” must be installed, ready, and compatible with the OCP version. Its exact version is **not stated**. (`install-openshell_installation_prerequisites.txt` — “Cluster requirements”)
   - OpenShift sandboxed containers provides Kata as “an optional runtime.” Running OpenShell sandboxes with Kata is “experimental in Red Hat OpenShift AI 3.6.” (`install-openshell_deployment_topology.txt` — “Deployment components”)
   - An exact required OCP version is **not stated**; the cluster must run a version “compatible with your OpenShell release and Red Hat OpenShift AI 3.6.” (`install-openshell_installation_prerequisites.txt` — “Cluster requirements”)
   - The cluster must use “the OVN-Kubernetes network plugin.” (`install-openshell_installation_prerequisites.txt` — “Cluster requirements”)
   - OpenShell needs “an operational OpenID Connect (OIDC) identity provider.” Red Hat build of Keycloak is documented as an option, not as mandatory. (`install-openshell_installation_prerequisites.txt` — “Authentication requirements”)
   - For Red Hat build of Keycloak, users “must also have verified email addresses for dashboard authentication.” (`install-openshell_installation_prerequisites.txt` — “Authentication requirements”)

5. **Providers, credentials, and MaaS/model connections**

   - Providers “configure connections to models and services, including the credentials needed to access them.” (`install-about_openshell_agent_workloads.txt` — “Gateways, workspaces, and sandboxes”)
   - Administrators manage “model and service providers.” (`install-about_openshell_agent_workloads.txt` — “Administrator and developer responsibilities”)
   - Specific MaaS configuration, provider types, credential injection mechanisms, token exchange, endpoints, or example model connections: **not stated**.

6. **Authentication**

   - CLI users need the gateway endpoint, matching CLI version, issuer URL, public CLI client ID, gateway API audience, and certificate trust. (`install-openshell_deployment_topology.txt` — “User access”)
   - The public CLI client uses “the authorization code flow with PKCE S256.” The user must have a browser that can reach and trust the issuer. (`install-openshell_installation_prerequisites.txt` — “Authentication requirements”; `install-connect_the_openshell_cli_to_a_gateway.txt` — “Before you begin”)
   - Non-interactive login, service accounts, and client-credentials login: **not stated**.
   - Device flow for CLI login: **not stated**. For the gateway API client, all flows must be disabled, including “OAuth 2.0 Device Authorization Grant if displayed.” (`install-register_the_openshell_gateway_api_client_in_keycloak.txt` — “Procedure”)
   - The gateway API client supplies the ID that identifies the gateway “as an audience in access tokens.” It is separate from the dashboard and CLI sign-in clients. (`install-register_the_openshell_gateway_api_client_in_keycloak.txt` — “About this task”)
   - The gateway API client is enabled with client authentication off, authorization off, and all authentication flows disabled. (`install-register_the_openshell_gateway_api_client_in_keycloak.txt` — “Procedure”)

7. **SPIFFE**

   - SPIFFE integration enables “SPIFFE Workload API socket provisioning for the OpenShell gateway and newly created sandbox supervisors.” (`administer-enable_spiffe_integration_in_openshell.txt` — “Enable SPIFFE integration in OpenShell”)
   - It is enabled by setting `server.providerTokenGrants.spiffe.enabled=true` and the socket path `/spiffe-workload-api/spire-agent.sock`. (`administer-enable_spiffe_integration_in_openshell.txt` — “Procedure”)
   - The documented verification confirms that “the configured Workload API socket is visible.” It “does not verify SVID acquisition.” (`administer-enable_spiffe_integration_in_openshell.txt` — “Results”)
   - Enabling it restarts the gateway and “might interrupt access”; the procedure says to use a “non-production environment.” (`administer-enable_spiffe_integration_in_openshell.txt` — “About this task”)
   - The installer can reset and remove these Helm settings during deployment updates. (`administer-enable_spiffe_integration_in_openshell.txt` — “Procedure”)

8. **Workbenches, notebooks, SDKs, external agents, and projects**

   - External agents are explicitly supported conceptually: “an external agent can use OpenShell to run selected code inside a sandbox.” (`install-about_openshell_agent_workloads.txt` — “What OpenShell provides”)
   - RHOAI workbenches, notebooks, data science projects, and a Python SDK for invoking OpenShell: **not stated**.
   - Python 3.12 and PyYAML 6.0.3 are installer workstation dependencies, not a documented agent SDK. (`install-openshell_installation_prerequisites.txt` — “Workstation requirements”)

9. **Policy**

   - Administrators can configure which “models, tools, services, and network endpoints workloads can access.” (`install-about_openshell_agent_workloads.txt` — “What OpenShell provides”)
   - Sandbox policies control access to “network resources and the filesystem.” (`install-about_openshell_agent_workloads.txt` — “Gateways, workspaces, and sandboxes”)
   - Specific egress-rule syntax, filesystem-rule syntax, default-deny behavior, DNS handling, policy examples, and enforcement limitations: **not stated**.
