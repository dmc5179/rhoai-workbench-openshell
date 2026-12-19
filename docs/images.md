# Workbench images

Status: built and verified locally on 2026-12-18. No image was pushed and no cluster was contacted. These are
lab images for an inferred RHOAI/OpenShell integration, not a Red Hat support statement.

## Bases and contents

The current defaults are the locally available RHOAI 3.5.2 Python 3.12 images:

| Image | Base | Local tag |
|---|---|---|
| Jupyter minimal CPU | `odh-workbench-jupyter-minimal-cpu-py312-rhel9@sha256:fc599e6fa421...` | `localhost/rhoai-workbench-openshell/jupyter:fc599e6fa421-790bc15` |
| code-server data science CPU | `odh-workbench-codeserver-datascience-cpu-py312-rhel9@sha256:45e357031442...` | `localhost/rhoai-workbench-openshell/code-server:45e357031442-790bc15` |

Both bases use `/opt/app-root/bin/python3` (Python 3.12.9) in their existing environment and default to UID
`1001`. The derived images remain UID `1001`; they do not redefine the inherited entrypoint or command. No root
step is used.

The build stages a wheelhouse under gitignored `out/wheels`, then installs from that wheelhouse with
`--no-cache-dir --no-index`. Both images add `wb-openshell==0.1.0`, `openshell==0.1.3`, and any OpenShell
dependency absent from the base. Measured additions were:

- Jupyter: `cloudpickle 3.1.3`, `googleapis-common-protos 1.76.0`, `grpcio 1.86.1`, `protobuf 7.37.1`,
  `openshell 0.1.3`, and `wb-openshell 0.1.0`.
- code-server: `grpcio 1.86.1`, `openshell 0.1.3`, and `wb-openshell 0.1.0`.

The example notebook is intentionally not copied. No credential, token, kubeconfig, CA, registry authentication,
or repository source tree is copied into either image.

## Build

The default is a dry run:

```console
scripts/build-images.sh
```

Build locally, without pulling either base or pushing a result:

```console
timeout 2400 env DRY_RUN=0 scripts/build-images.sh
```

Tags have the form
`localhost/rhoai-workbench-openshell/<jupyter|code-server>:<base-digest-12>-<git-short>`. The SDK and its
dependencies are downloaded as Python 3.12 manylinux wheels before the container builds; a disconnected build
therefore needs an equivalent pre-populated wheel source. Mirroring that source is P11 work.

RHOAI 3.6 is the target product, but the available cluster and bases were RHOAI 3.5.2. When digest-pinned 3.6
bases are available locally, substitute both inputs; the script passes their full digest references through the
`BASE_IMAGE` build argument and records the selected digest in the OCI label:

```console
JUPYTER_BASE='<3.6-jupyter-image>@sha256:<digest>' \
CODE_SERVER_BASE='<3.6-code-server-image>@sha256:<digest>' \
DRY_RUN=0 scripts/build-images.sh
```

Re-run all image tests and scans after substitution. Do not present the 3.5.2 results below as verification of
the future 3.6 images.

## Local verification

`tests/images/run.sh` checks imports and versions, `pip show`, base/derived `pip check` differences, default UID,
entrypoint, command, and credential-like file names added by the derived layers. The short result was:

```text
Jupyter: wb-openshell 0.1.0, openshell 0.1.3; no broken requirements
code-server: wb-openshell 0.1.0, openshell 0.1.3; no new conflict (base conflicts retained)
IMAGES-OK
```

The code-server base already reports incompatible `ray` constraints and protobuf constraints from
`databricks-sdk`, `kfp`, and `kfp-pipeline-spec`. The derived image reports the same set; the test fails if a
derived image adds a conflict.

Measured uncompressed image sizes from `podman image inspect` were:

| Image | Base bytes | Derived bytes | Delta |
|---|---:|---:|---:|
| Jupyter | 2,777,709,572 | 2,811,074,228 | 33,364,656 bytes (31.82 MiB) |
| code-server | 3,820,191,082 | 3,849,657,795 | 29,466,713 bytes (28.10 MiB) |

## Vulnerability scan delta

Grype 0.122.1 scanned both derived images and both digest-pinned bases from local Podman storage. The JSON reports
are under gitignored `out/scan`. Exact `(package, version, vulnerability ID, severity)` tuples were sorted and
compared with `comm`; base tuples were removed from each derived set.

| Image | Findings added by derived layers |
|---|---:|
| Jupyter | 0 |
| code-server | 0 |

This is a point-in-time delta, not a claim that either base has no vulnerabilities. Re-scan against the current
Grype database before deployment.

## Manual registry and ImageStream wiring

The following is a deployment procedure only; it was not run. A cluster administrator must select a registry
that every OpenShift node can pull from, arrange registry trust and pull credentials, and push both local tags.
For each image:

```console
podman tag <local-tag> <registry>/<repository>:<immutable-tag>
podman push <registry>/<repository>:<immutable-tag>
```

Record the registry-reported digest, then replace only the DockerImage placeholder in
`manifests/imagestreams/jupyter.yaml` or `manifests/imagestreams/code-server.yaml` with
`<registry>/<repository>@sha256:<digest>`. Keep a digest reference rather than a mutable tag. A cluster
administrator can then apply the ImageStreams in `redhat-ods-applications`:

```console
oc apply -f manifests/imagestreams/jupyter.yaml
oc apply -f manifests/imagestreams/code-server.yaml
```

The ImageStream dependency annotations advertise the same installed versions: `wb-openshell 0.1.0` and
`openshell 0.1.3`. Import and dashboard visibility remain P5/P6 cluster checks.
