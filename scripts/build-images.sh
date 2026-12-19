#!/usr/bin/env bash
set -euo pipefail

readonly JUPYTER_BASE_DEFAULT='registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9@sha256:fc599e6fa4217f68ec0512fef2817501d248fd2791db076f0ffb9b32b1eb7d11'
readonly CODE_SERVER_BASE_DEFAULT='registry.redhat.io/rhoai/odh-workbench-codeserver-datascience-cpu-py312-rhel9@sha256:45e35703144250c03b812ca381cd6dfcf3c023f7fe8bfeec28ba10f27ef73844'

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly REPO_ROOT
readonly DRY_RUN="${DRY_RUN:-1}"
readonly JUPYTER_BASE="${JUPYTER_BASE:-${JUPYTER_BASE_DEFAULT}}"
readonly CODE_SERVER_BASE="${CODE_SERVER_BASE:-${CODE_SERVER_BASE_DEFAULT}}"
GIT_SHORT="$(git -C "${REPO_ROOT}" rev-parse --short HEAD)"
readonly GIT_SHORT
IMAGE_VERSION="$(sed -n 's/^version = "\([^"]*\)"/\1/p' "${REPO_ROOT}/python/pyproject.toml")"
readonly IMAGE_VERSION

base_digest() {
    local image="$1"
    printf '%s\n' "${image##*@}"
}

short_digest() {
    local digest
    digest="$(base_digest "$1")"
    printf '%.12s\n' "${digest#sha256:}"
}

readonly JUPYTER_TAG="${JUPYTER_TAG:-localhost/rhoai-workbench-openshell/jupyter:$(short_digest "${JUPYTER_BASE}")-${GIT_SHORT}}"
readonly CODE_SERVER_TAG="${CODE_SERVER_TAG:-localhost/rhoai-workbench-openshell/code-server:$(short_digest "${CODE_SERVER_BASE}")-${GIT_SHORT}}"

run() {
    if [[ "${DRY_RUN}" == "1" ]]; then
        printf 'DRY-RUN:'
        printf ' %q' "$@"
        printf '\n'
    else
        "$@"
    fi
}

if [[ "${DRY_RUN}" != "0" && "${DRY_RUN}" != "1" ]]; then
    printf 'DRY_RUN must be 0 or 1\n' >&2
    exit 2
fi

cd "${REPO_ROOT}"
run mkdir -p out/wheels
run rm -f out/wheels/*.whl
run "${REPO_ROOT}/.venv/bin/python" -m pip wheel --no-deps --no-cache-dir \
    --wheel-dir out/wheels ./python
run "${REPO_ROOT}/.venv/bin/python" -m pip download --no-cache-dir \
    --only-binary=:all: --implementation cp --python-version 312 --abi cp312 \
    --platform manylinux2014_x86_64 --dest out/wheels openshell==0.1.3

run podman build --pull=never \
    --build-arg "BASE_IMAGE=${JUPYTER_BASE}" \
    --build-arg "BASE_DIGEST=$(base_digest "${JUPYTER_BASE}")" \
    --build-arg "IMAGE_VERSION=${IMAGE_VERSION}" \
    --file images/jupyter/Containerfile \
    --tag "${JUPYTER_TAG}" .

run podman build --pull=never \
    --build-arg "BASE_IMAGE=${CODE_SERVER_BASE}" \
    --build-arg "BASE_DIGEST=$(base_digest "${CODE_SERVER_BASE}")" \
    --build-arg "IMAGE_VERSION=${IMAGE_VERSION}" \
    --file images/code-server/Containerfile \
    --tag "${CODE_SERVER_TAG}" .

printf 'JUPYTER_IMAGE=%s\nCODE_SERVER_IMAGE=%s\n' "${JUPYTER_TAG}" "${CODE_SERVER_TAG}"
