# Air-gapped workbench deployment

This runbook covers the two derived RHOAI workbench images, the `wb-openshell` wheel and its Python dependency
closure, and the Python-capable OpenShell sandbox template. RHOAI, OpenShell, Keycloak, the internal registry,
and the internal Python index are prerequisites. Except where an existing live result is cited, this workflow is
**UNVERIFIED** in a disconnected environment.

Red Hat product basis, read through the Red Hat Offline Knowledge Portal:

- *Installing and uninstalling OpenShift AI Self-Managed in a disconnected environment - Red Hat OpenShift AI
  Self-Managed 2.25* documents mirroring required RHOAI images to a private registry.
- *Disconnected environments - OpenShift Container Platform 4.22* documents oc-mirror v2 and says it generates
  IDMS resources for digest pulls and ITMS resources for tag pulls.
- *How to install packages from PyPI mirror on Red Hat OpenShift AI (RHOAI) workbenches in disconnected
  environment* documents selecting a private Python index, although that KCS is marked unverified and applies to
  older RHOAI releases. The internal-index pattern below was independently live-tested by the read-only
  `rhoai-airgap-extension-gallery` reference, but not for this repository's package closure.

## Image inventory

The build inputs are pinned. The derived Jupyter and code-server images have never been pushed, so they have no
registry digest in this repository. Build and push them, record each registry-reported digest, and update the
ImageStream placeholders in `manifests/imagestreams/`; never reuse the base digest for a derived image.

| Purpose | Digest-pinned source image | Pin source |
| --- | --- | --- |
| Jupyter minimal CPU workbench base | `registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9@sha256:fc599e6fa4217f68ec0512fef2817501d248fd2791db076f0ffb9b32b1eb7d11` | `images/jupyter/Containerfile:1-4`; duplicate build default at `scripts/build-images.sh:4` |
| code-server data science CPU workbench base | `registry.redhat.io/rhoai/odh-workbench-codeserver-datascience-cpu-py312-rhel9@sha256:45e35703144250c03b812ca381cd6dfcf3c023f7fe8bfeec28ba10f27ef73844` | `images/code-server/Containerfile:1-4`; duplicate build default at `scripts/build-images.sh:5` |

These are the locally tested RHOAI 3.5.2 bases, not RHOAI 3.6 bases (`docs/images.md:8-13,48-59`). Their use for
the RHOAI 3.6 target is **UNVERIFIED**. Substitute only approved, digest-pinned 3.6 images and rerun image tests and
scans when those pins are available.

The successful `python-safe` OpenShell workload template used
`registry.access.redhat.com/ubi9/ubi` with system `/usr/bin/python3` (`docs/live-results-2026-12-23.md:82-91`).
The tested reference was
`registry.access.redhat.com/ubi9/ubi@sha256:2d21cd0f4df65ece0483d3c4469887d09070077ebef20efb9f3da67016718096`
(`docs/live-results-2026-12-23.md:89`). Mirror that exact digest, or approve and pin a newer UBI 9 digest and rerun
the P14 check; never deploy the mutable tag. Do not use `registry.access.redhat.com/ubi9/python-312`: its `/opt/app-root` venv fails under the default
OpenShell filesystem policy, as described below.

## Mirroring the image inputs

Add the two known bases to the site's oc-mirror v2 ImageSetConfiguration, following the platform repository's
`mirror/imageset-config.yaml` `additionalImages` pattern. Add the separately resolved, digest-pinned UBI image as
a third entry before running the mirror; it is intentionally absent here because the tested digest was not saved.

```yaml
apiVersion: mirror.openshift.io/v2alpha1
kind: ImageSetConfiguration
mirror:
  additionalImages:
    - name: registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9@sha256:fc599e6fa4217f68ec0512fef2817501d248fd2791db076f0ffb9b32b1eb7d11
    - name: registry.redhat.io/rhoai/odh-workbench-codeserver-datascience-cpu-py312-rhel9@sha256:45e35703144250c03b812ca381cd6dfcf3c023f7fe8bfeec28ba10f27ef73844
```

Authenticate the connected host to `registry.redhat.io`, mirror into the approved internal registry, transfer the
oc-mirror archive/workspace and checksums under site policy, then inspect the generated
`working-dir/cluster-resources`. These inputs are digest-pinned, so they need an IDMS and not an ITMS. IDMS/ITMS
resources are cluster-scoped. The shared lab cluster forbids IDMS, so applying mirror policy and proving source
registry blocking are **UNVERIFIED**. Obtain cluster-owner approval and review all mappings before applying any
generated resource.

Build both derived workbench images on the disconnected side with the base images preloaded under their original
digest names, or replace `JUPYTER_BASE` and `CODE_SERVER_BASE` with approved internal-registry digest references.
The build already uses `podman build --pull=never` (`scripts/build-images.sh:55-67`). Push the outputs and update:

- `manifests/imagestreams/jupyter.yaml:19` with the derived Jupyter digest; and
- `manifests/imagestreams/code-server.yaml:19` with the derived code-server digest.

Applying ImageStreams and starting workbenches are cluster changes and are outside this documentation task.

## Pinned Python dependency closure

`python/pyproject.toml:10-13` directly requires `httpx>=0.27` and `openshell==0.1.3`. The OpenShell SDK brings in
`grpcio` and the other transitive packages. `python/requirements-airgap.txt` is the complete Python 3.12 closure
resolved from PyPI on 2026-12-28 with:

```console
uv pip compile python/pyproject.toml --python-version 3.12 \
  --generate-hashes --output-file python/requirements-airgap.txt
```

The generated file pins and hashes 12 packages: `anyio`, `certifi`, `cloudpickle`,
`googleapis-common-protos`, `grpcio`, `h11`, `httpcore`, `httpx`, `idna`, `openshell`, `protobuf`, and
`typing-extensions`. It does not include this repository's local `wb-openshell` wheel; build that separately.
Regenerate and review the closure whenever `pyproject.toml`, Python, architecture, or package policy changes.

### Connected-side wheelhouse

Use a clean Python 3.12 build environment on the connected staging host. Build the local project wheel and
download only wheels for the target workbench platform. Hash checking verifies selected downloads against the
lock file:

```console
mkdir -p out/wheels
python3.12 -m pip wheel --no-deps --no-cache-dir \
  --wheel-dir out/wheels ./python
python3.12 -m pip download --require-hashes --only-binary=:all: \
  --implementation cp --python-version 312 --abi cp312 \
  --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 \
  --dest out/wheels \
  --requirement python/requirements-airgap.txt
python3.12 -m pip hash out/wheels/wb_openshell-0.1.0-*.whl
```

Record the local wheel hash in the release manifest, scan all wheels, and transfer the wheelhouse plus checksums.
The current `scripts/build-images.sh:49-53` builds the local wheel and downloads the OpenShell closure from the
Internet; do that connected-side, then carry `out/wheels`, or modify the future build workflow to skip downloads.
Running that script unchanged in the air gap is **UNVERIFIED** and will fail when pip tries the public index.

On the disconnected build host, the Containerfiles copy `out/wheels/*.whl` and install with
`--no-index --find-links=/tmp/wheels` (`images/jupyter/Containerfile:12-15` and
`images/code-server/Containerfile:12-15`). This is the preferred immutable-image path.

### Local offline-install verification (2026-12-29)

The CPython 3.12 Linux x86_64 closure was verified locally from base commit `75c8a04`. All 12 locked
dependencies resolved as binary wheels; no package required an sdist or lacked a matching hash. Building
`wb-openshell` produced one additional pure-Python wheel, for 13 files total in the wheelhouse.

The connected download and local build used:

```console
mkdir -p out/wheels-test
python -m pip download --require-hashes \
  --requirement python/requirements-airgap.txt --only-binary=:all: \
  --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 \
  --python-version 312 --implementation cp --dest out/wheels-test
python -m pip wheel --no-deps --no-cache-dir \
  --wheel-dir out/wheels-test ./python
ls out/wheels-test | wc -l
```

Installation was then tested with networking disabled in
`registry.access.redhat.com/ubi9/python-312@sha256:a35f8ad270a22b2e2ca01d7bd10919caeb540518b412354f2933b30d04e91423`:

```console
podman run --rm --network none \
  -v "$PWD/out/wheels-test:/wheels:ro,Z" \
  -v "$PWD/python/requirements-airgap.txt:/requirements-airgap.txt:ro,Z" \
  registry.access.redhat.com/ubi9/python-312 \
  bash -lc 'pip install --no-index --find-links /wheels --require-hashes \
    -r /requirements-airgap.txt && \
    pip install --no-index --find-links /wheels --no-deps wb_openshell && \
    pip check && \
    python -c "import wb_openshell, openshell; print(wb_openshell.__all__[:5])"'
```

The two installs succeeded without network access, `pip check` reported no broken requirements, and the import
printed the first five public symbols. This verifies the standalone wheelhouse installation mechanism locally.
Building or running the derived RHOAI images in a disconnected site, serving the closure from an internal index,
and all live or cluster checks remain **UNVERIFIED**.

### Internal index or standalone wheelhouse

For centrally served packages, upload the exact approved wheel set to an internal PEP 503-compatible index such
as Nexus, Artifactory, devpi, or the site's existing mirror. Configure workbenches with an HTTPS
`PIP_INDEX_URL`, mount the internal CA, and set `PIP_CERT`/`SSL_CERT_FILE`; do not use `--trusted-host` or disable
TLS verification. The read-only `rhoai-airgap-extension-gallery` reference live-tested this CA-and-index pattern
with public PyPI blocked (`docs/04-configure-workbenches.md` and `docs/reference/test-results.md`). No separate
directory matching `pypi` was found within depth three under the supplied research root.

For an immutable wheelhouse with no package server:

```console
python3 -m pip install --no-index --find-links=/approved/wheels \
  --require-hashes --requirement python/requirements-airgap.txt
python3 -m pip install --no-index --find-links=/approved/wheels \
  wb-openshell==0.1.0
```

The second command relies on the separately recorded hash for the locally built wheel. The image build itself
already installs from its copied wheelhouse and does not require runtime index egress.

## Python-safe sandbox template

Use an approved internal mirror of the digest-pinned UBI image and create a dedicated workload template whose
command is compatible with `wb_openshell.SandboxRunner`. Add only that template name to
`OPENSHELL_ALLOWED_TEMPLATES` and select it with `OPENSHELL_CODE_TEMPLATE`.

The live 2026-12-28 result is important: `ubi9/python-312` starts Python from a venv under `/opt/app-root`, but
the default OpenShell sandbox filesystem policy does not allow reading `/opt`. Python fails during
`init_import_site` with `PermissionError`. `ubi9/ubi` works because `/usr/bin/python3` is under the policy's
readable `/usr` tree (`docs/client-library.md:66-80`; `docs/live-results-2026-12-23.md:82-91`). Do not broaden the
filesystem policy merely to accommodate the workbench-oriented image without a separate security review.

Template creation is a gateway administration action. The image must already be present in the internal registry,
and its exact digest must be in the site record. Verify `run(code=...)` returns the expected output before exposing
the template to workbenches.

## Notebook network and CA requirements

The notebook must reach only internal endpoints required for its role: the OpenShell gateway Route or approved
gateway Service path, the Keycloak token endpoint, DNS, and optionally the internal Python index and internal
registry/build service. Preserve certificate verification with the gateway, Keycloak, registry, and index CA
chains mounted or included in the RHOAI trusted bundle.

The NetworkPolicy caveats from `docs/manifests.md:28-64` are mandatory design inputs:

- NetworkPolicy selects the entire Notebook pod, including injected sidecars, not just the user container.
- On AWS Classic load balancers where `router-default` has `ROUTER_USE_PROXY_PROTOCOL=true`, a direct TLS
  connection to `router-internal-default` is reset because the router expects a PROXY header first. The base
  namespace-selector path therefore does not work in that topology.
- The live fallback allowed the external router load balancer's current `/32` addresses with `ipBlock`. Those
  addresses can change, so the policy becomes stale and must be reconciled. DNS names cannot be used in standard
  Kubernetes NetworkPolicy.
- A gateway-Service path that bypasses the ingress router is a design option, but it needs gateway ingress policy,
  Keycloak reachability, correct TLS authority/SNI handling, and security review. It is **UNVERIFIED**.
- The notebook egress policy also covers the `kube-rbac-proxy` sidecar; browser access can fail if its required
  destinations are omitted.

Do not copy lab IPs or hostnames into manifests. Use `<router-lb-ip>/32`, `<apps-domain>`, and other site-local
values, then verify them immediately before deployment.

## Disconnected acceptance checks

These checks remain **UNVERIFIED** until backlog P11 runs in a network-isolated environment:

1. Build both workbench images with public PyPI and source registries blocked; prove `podman build --pull=never`
   uses only pre-staged bases and wheels.
2. Verify every deployed image is an internal-registry `@sha256:` reference and record the two derived digests
   plus the `python-safe` UBI digest.
3. In both workbench variants, import `wb_openshell`, `openshell`, `grpc`, and `httpx`; run `pip check`; and verify
   versions against `python/requirements-airgap.txt`.
4. Prove package installation succeeds from the internal HTTPS index or wheelhouse with public PyPI blocked and
   certificate verification enabled.
5. Run `python-safe` through the library and verify expected stdout and exit code. Confirm an unapproved template
   is rejected.
6. Verify the selected router/gateway path under the final NetworkPolicy, then prove unrelated Internet egress is
   denied without breaking required workbench sidecars.
