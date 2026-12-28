#!/usr/bin/env bash
set -euo pipefail

repo_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
venv_python="${repo_dir}/.venv/bin/python"
crd="${repo_dir}/docs/research/cluster-readonly/notebooks.kubeflow.org.crd.json"

if command -v kustomize >/dev/null 2>&1; then
  build=(kustomize build)
elif command -v oc >/dev/null 2>&1; then
  build=(oc kustomize)
elif command -v kubectl >/dev/null 2>&1; then
  build=(kubectl kustomize)
else
  echo "No offline Kustomize-capable command found" >&2
  exit 1
fi

if [[ ! -x $venv_python ]] || ! "$venv_python" -c 'import jsonschema' 2>/dev/null; then
  echo "Missing jsonschema in ${repo_dir}/.venv" >&2
  exit 1
fi

tmp_dir=$(mktemp -d)
trap 'rm -rf "$tmp_dir"' EXIT
jq -e '.spec.versions[] | select(.name == "v1") | .schema.openAPIV3Schema' \
  "$crd" >"${tmp_dir}/notebook-schema.json"

contract_env='["OPENSHELL_ENDPOINT","OPENSHELL_WORKSPACE","OPENSHELL_GATEWAY_CONNECT_ADDRESS","OPENSHELL_GATEWAY_CA","OPENSHELL_TOKEN_URL","OPENSHELL_CLIENT_ID","OPENSHELL_SA_TOKEN_PATH","OPENSHELL_AUTH_MODE","OPENSHELL_STATIC_TOKEN_FILE","OPENSHELL_ALLOWED_TEMPLATES","OPENSHELL_CODE_TEMPLATE"]'

for overlay in "${repo_dir}"/manifests/overlays/*; do
  overlay_name=${overlay##*/}
  rendered="${tmp_dir}/${overlay_name}.yaml"
  notebook="${tmp_dir}/${overlay_name}-notebook.json"
  "${build[@]}" "$overlay" >"$rendered"
  yq eval-all -o=json 'select(.kind == "Notebook")' "$rendered" >"$notebook"
  jq -e '.kind == "Notebook" and .apiVersion == "kubeflow.org/v1"' "$notebook" >/dev/null
  "$venv_python" "${repo_dir}/tests/manifests/validate_notebook.py" \
    "$notebook" "${tmp_dir}/notebook-schema.json"

  jq -e --argjson required "$contract_env" '
    [.spec.template.spec.containers[] | select(.name == "openshell-workbench") | .env[].name] as $actual
    | ($required - $actual | length) == 0
  ' "$notebook" >/dev/null
  jq -e '.spec.template.spec | has("serviceAccountName") | not' "$notebook" >/dev/null
  if yq eval-all -e 'select(.kind == "Secret")' "$rendered" >/dev/null 2>&1; then
    echo "Rendered Secret object found in ${overlay_name}" >&2
    exit 1
  fi

  if [[ $overlay_name == auth-static ]]; then
    jq -e '
      [.spec.template.spec.volumes[] | select(has("projected"))] | length == 0
    ' "$notebook" >/dev/null
    jq -e '
      [.spec.template.spec.volumes[] | select(.secret.secretName? == "openshell-static-token")] | length == 1
    ' "$notebook" >/dev/null
    jq -e '
      [.spec.template.spec.containers[0].env[] | select(.name == "OPENSHELL_AUTH_MODE")][0].value == "static"
    ' "$notebook" >/dev/null
  else
    jq -e '
      [.spec.template.spec.volumes[]?.projected.sources[]?.serviceAccountToken? | select(.)] as $tokens
      | ($tokens | length) == 1
      and ($tokens[0].audience != "https://kubernetes.default.svc")
      and ($tokens[0].expirationSeconds <= 3600)
    ' "$notebook" >/dev/null
  fi
  echo "MANIFEST-OK ${overlay_name}"
done

yamllint -d "{extends: default, rules: {line-length: disable}}" \
  "${repo_dir}/manifests" "${repo_dir}/keycloak"
echo "MANIFEST-TESTS-OK"
