#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
readonly REPO_ROOT
readonly JUPYTER_BASE='registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9@sha256:fc599e6fa4217f68ec0512fef2817501d248fd2791db076f0ffb9b32b1eb7d11'
readonly CODE_SERVER_BASE='registry.redhat.io/rhoai/odh-workbench-codeserver-datascience-cpu-py312-rhel9@sha256:45e35703144250c03b812ca381cd6dfcf3c023f7fe8bfeec28ba10f27ef73844'
GIT_SHORT="$(git -C "${REPO_ROOT}" rev-parse --short HEAD)"
readonly GIT_SHORT
readonly JUPYTER_IMAGE="${JUPYTER_IMAGE:-localhost/rhoai-workbench-openshell/jupyter:fc599e6fa421-${GIT_SHORT}}"
readonly CODE_SERVER_IMAGE="${CODE_SERVER_IMAGE:-localhost/rhoai-workbench-openshell/code-server:45e357031442-${GIT_SHORT}}"

metadata_value() {
    podman image inspect "$1" --format "{{json .Config.$2}}"
}

check_image() {
    local name="$1"
    local image="$2"
    local base="$3"
    local base_conflicts
    local image_conflicts
    local new_conflicts
    local unexpected

    printf 'Checking %s (%s)\n' "${name}" "${image}"
    podman run --rm --pull=never --entrypoint python3 "${image}" -c \
        "import wb_openshell, openshell; print(wb_openshell.__version__, openshell.__version__ if hasattr(openshell, '__version__') else 'n/a')"
    podman run --rm --pull=never --entrypoint python3 "${image}" -m pip show wb-openshell openshell |
        awk '/^(Name|Version):/'
    podman run --rm --pull=never --entrypoint python3 "${image}" -m pip show openshell |
        awk '$1 == "Version:" { if ($2 != "0.1.3") exit 1; found=1 } END { if (!found) exit 1 }'
    base_conflicts="$(podman run --rm --pull=never --entrypoint python3 "${base}" -m pip check 2>&1 || true)"
    image_conflicts="$(podman run --rm --pull=never --entrypoint python3 "${image}" -m pip check 2>&1 || true)"
    new_conflicts="$(comm -13 \
        <(printf '%s\n' "${base_conflicts}" | sort -u) \
        <(printf '%s\n' "${image_conflicts}" | sort -u))"
    if [[ -n "${new_conflicts}" ]]; then
        printf 'New pip conflicts in %s:\n%s\n' "${name}" "${new_conflicts}" >&2
        exit 1
    fi
    if [[ "${image_conflicts}" != 'No broken requirements found.' ]]; then
        printf '%s inherits base pip conflicts; no new conflict was added\n' "${name}"
    fi

    for field in User Entrypoint Cmd; do
        if [[ "$(metadata_value "${image}" "${field}")" != "$(metadata_value "${base}" "${field}")" ]]; then
            printf '%s metadata differs for %s\n' "${field}" "${name}" >&2
            exit 1
        fi
    done

    unexpected="$(podman diff "${image}" |
        awk '$1 == "A" || $1 == "C" { print $2 }' |
        grep -Ei '(^|/)([^/]*(token|secret)[^/]*|[^/]*\.kubeconfig)$' || true)"
    if [[ -n "${unexpected}" ]]; then
        printf 'Credential-like file names added by %s layers:\n%s\n' "${name}" "${unexpected}" >&2
        exit 1
    fi
}

cd "${REPO_ROOT}"
check_image jupyter "${JUPYTER_IMAGE}" "${JUPYTER_BASE}"
check_image code-server "${CODE_SERVER_IMAGE}" "${CODE_SERVER_BASE}"
printf 'IMAGES-OK\n'
