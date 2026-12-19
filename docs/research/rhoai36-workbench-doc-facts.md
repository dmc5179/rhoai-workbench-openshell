1. Creating workbenches through the Notebook CRD

- Required Notebook CRD fields, general annotations/labels, and a complete creation manifest: **not stated** in the supplied documentation.
- Whether `runtimeClassName`, tolerations, `nodeSelector`, or pod/container `securityContext` fields are allowed, preserved, defaulted, or overwritten: **not stated**.
- For MLflow integration, the Notebook resource uses the annotation `opendatahub.io/mlflow-instance`, whose value “must be the name of the MLflow instance CR.” (`develop-mlflow_workbench_integration.txt`, “Annotation lifecycle”)
- The annotation can be added “to a stopped notebook or include[d] … when you create a new notebook.” (`develop-mlflow_workbench_integration.txt`, “Annotation lifecycle”)
- A mutating webhook “injects three environment variables into the notebook container before the pod starts”: `MLFLOW_TRACKING_URI`, `MLFLOW_K8S_INTEGRATION`, and `MLFLOW_TRACKING_AUTH`. (`develop-mlflow_workbench_integration.txt`, “How the integration works”)
- MLflow webhook failures are non-blocking: “MLflow integration failures do not block workbench admission.” If the URI cannot be determined, the webhook omits `MLFLOW_TRACKING_URI` but still allows startup. (`develop-mlflow_workbench_integration.txt`, “Non-blocking behavior”)
- Removing the MLflow annotation requires the `kubeflow-resource-stopped` annotation. The validating webhook “validates the annotation state, not the actual pod state,” and rejects removal otherwise. (`develop-mlflow_workbench_integration.txt`, “Annotation lifecycle”)
- Dashboard-managed creation automatically adds the MLflow annotation when Dashboard, MLflow, and Workbenches are all set to `Managed`. (`develop-mlflow_workbench_integration.txt`, “Configuration methods”)

2. Hardware profiles

- Hardware profiles and what they configure or inject into workbenches are **not stated** in the supplied documentation.
- The UI procedures only say that “Container size determines the CPU and memory resources allocated to your workbench.” (`cw.txt`, “Create a workbench with the Jupyter CPU universal image”; “Create a workbench with the Code Server CPU image”)

3. Workbench storage

- OpenShift AI uses persistent storage for “workbenches, project data, and model training.” (`develop-configuring_cluster_storage.txt`, “Persistent storage for workbenches”)
- Persistent storage is provisioned through “OpenShift storage classes and persistent volumes.” (`develop-configuring_cluster_storage.txt`, “Persistent storage for workbenches”)
- Adding cluster storage creates “a new persistent volume claim (PVC) … with the storage size that you defined.” (`develop-configuring_cluster_storage.txt`, “Add cluster storage to your project”)
- RWO storage “can be attached to a single workbench or pod at a time”; RWO is the default and “cannot be disabled by the administrator.” (`develop-configuring_cluster_storage.txt`, “Access modes”)
- RWX storage “can be attached to many workbenches simultaneously” and permits multiple workbenches “to access and write to the same storage volume at the same time.” (`develop-configuring_cluster_storage.txt`, “Access modes”; “Using shared storage (RWX)”)
- The docs warn that simultaneous modification can cause “data corruption or data loss” and recommend file locking, transactions, or shared-storage-aware frameworks. (`develop-configuring_cluster_storage.txt`, “Using shared storage (RWX)”)
- Storage classes come from “the underlying OpenShift cluster”; cluster administrators configure them, and OpenShift AI administrators enable specific classes and access modes. (`develop-configuring_cluster_storage.txt`, “Storage classes in OpenShift AI”)
- Users can select only “enabled storage classes and access modes.” (`develop-configuring_cluster_storage.txt`, “Storage classes in OpenShift AI”)
- OpenShift AI can have a default storage class “different from the default storage class in OpenShift.” (`configure-managing_storage_classes.txt`, “Configure the default storage class for your cluster”)
- A storage class cannot be changed on an existing storage instance; data must be migrated “to a new cluster storage instance.” (`develop-configuring_cluster_storage.txt`, “Change the storage class for an existing cluster storage instance”)
- Cluster storage can be connected to a specific existing workbench, with a standard path beginning with `/opt/app-root/src` or a custom mount path. (`develop-configuring_cluster_storage.txt`, “Add cluster storage to your project”)
- Shared cluster storage between workbenches is supported through RWX. (`develop-configuring_cluster_storage.txt`, “Using shared storage (RWX)”)
- Ephemeral-volume options or an ephemeral workbench-storage mode: **not stated**. Runtime-installed packages are not persistent: they “must be reinstalled if you stop and restart the workbench.” (`cw.txt`, “Create a workbench with the Jupyter CPU universal image”; “Create a workbench with the Code Server CPU image”)

4. Connections and secrets in workbenches

- Workbench environment variables are “injected into the workbench container at startup.” (`cw.txt`, “Environment variable types for workbenches”)
- `Secret` creates a Kubernetes Secret in the project namespace from entered key/value pairs or an uploaded environment file. (`cw.txt`, “Environment variable types for workbenches”)
- `Existing secret` references a pre-existing Secret “without displaying or duplicating its values” and can inject all or selected keys. (`cw.txt`, “Environment variable types for workbenches”)
- Existing-secret values are represented by “individual `secretKeyRef` entries under `env[]` for each selected key.” (`cw.txt`, “Existing secrets compared with connections”)
- Eligible existing secrets must be `Opaque`, lack the connection-type annotations, lack `opendatahub.io/dashboard=true`, and reside in the same project namespace. (`cw.txt`, “Secret eligibility criteria”)
- Listing existing secrets requires permission “to list secrets in the project namespace.” (`cw.txt`, “RBAC requirement”)
- Secret values are never displayed; “Only key names are visible.” (`cw.txt`, “Secret eligibility for the existing secret dropdown”)
- Changed secret values require a workbench restart because they “are set when the workbench starts.” (`cw.txt`, “Workbench restart requirement”)
- Connections are reusable OpenShift AI-managed abstractions for “S3 object storage, databases, or URIs” and can be shared across multiple workbenches in a project. (`cw.txt`, “Existing secrets compared with connections”)
- Connections use a `secretRef` under `envFrom[]` that “injects all keys from the connection secret.” (`cw.txt`, “Existing secrets compared with connections”)
- Secret or connection volume mounts into workbenches are **not stated**; the documented mechanisms are environment-variable injection through `env[]` and `envFrom[]`.

5. MLflow integration

- A workbench gets automatic MLflow configuration through `opendatahub.io/mlflow-instance`. (`develop-mlflow_workbench_integration.txt`, “MLflow workbench integration”)
- `MLFLOW_TRACKING_URI` is constructed from “the GatewayAPI hostname and the MLflow instance name.” (`develop-mlflow_workbench_integration.txt`, “How the integration works”)
- `MLFLOW_K8S_INTEGRATION=true` enables “Kubernetes service account token authentication,” while `MLFLOW_TRACKING_AUTH=kubernetes-namespaced` selects namespace-scoped authentication. (`develop-mlflow_workbench_integration.txt`, “How the integration works”)
- The controller creates `<notebook_name>-mlflow`, a namespace-scoped RoleBinding granting the workbench service account permissions from `mlflow-operator-mlflow-integrationClusterRole`. (`develop-mlflow_workbench_integration.txt`, “How the integration works”)
- The RoleBinding has a controller owner reference and is “automatically deleted when the notebook is deleted.” (`develop-mlflow_workbench_integration.txt`, “How the integration works”)
- The automatic integration supports logging “parameters, metrics, and tags.” S3-backed `mlflow.log_artifact()` requires additional configuration. (`develop-mlflow_workbench_integration.txt`, “Limitations”)
- Agent tracing, OpenTelemetry tracing, trace storage, or automatic tracing of OpenShell agents in MLflow: **not stated**.

6. Calling MaaS models from a notebook

- The notebook uses the MaaS gateway base URL extracted from the external endpoint. For an endpoint such as `https://maas.apps.cluster.example.com/llm/facebook-opt-125m`, the base is `https://maas.apps.cluster.example.com`. (`develop-test_maas_models_in_notebook.txt`, “Procedure”)
- Models are listed at `<MAAS_BASE>/maas-api/v1/models`. (`develop-test_maas_models_in_notebook.txt`, “Procedure”)
- The returned model URL is used for completion requests at `<MODEL_URL>/v1/completions`. (`develop-test_maas_models_in_notebook.txt`, “Procedure”)
- Access requires “a temporary API key or … a permanent API key.” (`develop-test_maas_models_in_notebook.txt`, “Before you begin”)
- The sample accepts the key from `DEMO_API_KEY`, `MAAS_API_KEY`, or `API_KEY` and sends it as `Authorization: Bearer <token>`. (`develop-test_maas_models_in_notebook.txt`, “Procedure”)
- The setup output reports only whether the key is set; it prints the configuration “without exposing the API key value.” (`develop-test_maas_models_in_notebook.txt`, “Results”)
- The sample expects an HTTP 200 completion response and uses HTTP 429 responses to demonstrate rate limiting. (`develop-test_maas_models_in_notebook.txt`, “Results”)

7. Agents, OpenShell, sandboxes, Kata, and runtime classes

- OpenShift AI supports agentic workflows through MCP, which lets models “discover available tools, send requests, and process tool responses.” (`develop-configure_agentic_workflows.txt`, “How OpenShift AI supports agentic workflows”)
- Administrators configure MCP servers at the platform level, users deploy a model with tool-calling capabilities, and tool calls can be tested in the generative AI playground. (`develop-configure_agentic_workflows.txt`, “How OpenShift AI supports agentic workflows”)
- MCP servers can be deployed from the “AI Hub MCP Catalog” and managed with the “MCP Lifecycle Operator.” (`develop-configure_agentic_workflows.txt`, “How OpenShift AI supports agentic workflows”)
- OpenShell, OpenShell agent sandboxes, sandbox lifecycle or isolation, Kata Containers, Kubernetes runtime classes, and assigning a `runtimeClassName` to workbench pods: **not stated**.
