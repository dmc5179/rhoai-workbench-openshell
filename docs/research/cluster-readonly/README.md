# Read-only cluster facts (2026-12-18)

Collected with read-only `oc get` from the shared test cluster. No values from Secrets.

- RHOAI operator `rhods-operator.3.5.2` (the cluster runs RHOAI **3.5.2**, not 3.6); RHBK operator `rhbk-operator.v26.6.9-opr.2`.
- Kubernetes service account issuer: `https://kubernetes.default.svc`.
- MLflow instance CR name: `mlflow`.
- Notebook CRD `notebooks.kubeflow.org` versions v1, v1alpha1, v1beta1; storage version v1 (`notebooks.kubeflow.org.crd.json`).
- Existing dashboard-created Notebook shape (`notebook-shape-example.json`, names genericised): pod service account = the Notebook name;
  `kube-rbac-proxy` sidecar; trusted CA bundle mounted at `/etc/pki/tls/custom-certs` with `SSL_CERT_FILE`,
  `REQUESTS_CA_BUNDLE`, `PIP_CERT` set; annotations `notebooks.opendatahub.io/inject-auth`,
  `notebooks.opendatahub.io/last-image-selection`; labels `app`, `opendatahub.io/dashboard`, `opendatahub.io/odh-managed`.
- Workbench images (ImageStreams in `redhat-ods-applications`, tag 3.5):
  - Jupyter minimal CPU: `registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9@sha256:fc599e6fa4217f68ec0512fef2817501d248fd2791db076f0ffb9b32b1eb7d11`
  - Jupyter data science CPU: `registry.redhat.io/rhoai/odh-workbench-jupyter-datascience-cpu-py312-rhel9@sha256:07d791765ec0a9d3210e9cfc9f2cbac56ef4489ac5bc52e6b6f57e4c637bb308`
  - code-server data science CPU: `registry.redhat.io/rhoai/odh-workbench-codeserver-datascience-cpu-py312-rhel9@sha256:45e35703144250c03b812ca381cd6dfcf3c023f7fe8bfeec28ba10f27ef73844`
