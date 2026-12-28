#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

declare -a RESULT_TARGETS=()
declare -a RESULT_STATES=()
declare -a RESULT_DETAILS=()
FAILURES=0

record() {
  RESULT_TARGETS+=("$1")
  RESULT_STATES+=("$2")
  RESULT_DETAILS+=("$3")
  if [[ $2 == FAIL ]]; then
    FAILURES=$((FAILURES + 1))
  fi
}

ensure_kubeconform() {
  if command -v kubeconform >/dev/null 2>&1; then
    KUBECONFORM=$(command -v kubeconform)
    return
  fi

  local version=v0.6.7
  local asset=kubeconform-linux-amd64.tar.gz
  local base="https://github.com/yannh/kubeconform/releases/download/${version}"
  curl --fail --location --silent --show-error "${base}/${asset}" -o "$TMP_DIR/$asset"
  curl --fail --location --silent --show-error "${base}/CHECKSUMS" -o "$TMP_DIR/CHECKSUMS"
  (cd "$TMP_DIR" && grep "  ${asset}$" CHECKSUMS | sha256sum --check --status -)
  tar -xzf "$TMP_DIR/$asset" -C "$TMP_DIR" kubeconform
  KUBECONFORM="$TMP_DIR/kubeconform"
}

if command -v oc >/dev/null 2>&1; then
  KUSTOMIZE=(oc kustomize)
elif command -v kubectl >/dev/null 2>&1; then
  KUSTOMIZE=(kubectl kustomize)
elif command -v kustomize >/dev/null 2>&1; then
  KUSTOMIZE=(kustomize build)
else
  echo "ERROR: oc, kubectl, or kustomize is required" >&2
  exit 2
fi

ensure_kubeconform

validate_rendered() {
  local rendered=$1
  "$KUBECONFORM" -strict -summary -ignore-missing-schemas \
    -schema-location default \
    -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json' \
    "$rendered"
}

cd "$ROOT"
mapfile -t kustomizations < <(
  find . -type f \( -name kustomization.yaml -o -name kustomization.yml \) \
    -not -path './.git/*' -not -path './out/*' -not -path './secrets/*' | sort
)
for file in "${kustomizations[@]}"; do
  target=${file#./}
  target=${target%/*}
  output="$TMP_DIR/kustomize-${#RESULT_TARGETS[@]}.yaml"
  log="$TMP_DIR/kustomize-${#RESULT_TARGETS[@]}.log"
  if ! "${KUSTOMIZE[@]}" "$target" >"$output" 2>"$log"; then
    cat "$log" >&2
    record "kustomize:$target" FAIL "render failed"
  elif [[ $target != manifests/notebook-egress/overlays/ipblock ]] &&
    grep -Eq '(^|[^0-9])(192\.0\.2|198\.51\.100|203\.0\.113)\.[0-9]{1,3}/(24|32)([^0-9]|$)' "$output"; then
    record "kustomize:$target" FAIL "render contains a TEST-NET placeholder CIDR"
  elif ! validate_rendered "$output" >"$log" 2>&1; then
    cat "$log" >&2
    record "kustomize:$target" FAIL "schema validation failed"
  else
    cat "$log"
    record "kustomize:$target" PASS "rendered and validated"
  fi
done

mapfile -t charts < <(
  find . -type f -name Chart.yaml -not -path './.git/*' -not -path './out/*' \
    -not -path './secrets/*' | sort
)
mapfile -t remote_charts < <(
  grep -rhoE 'oci://[^"[:space:],}]+' . --include='*.json' --include='*.yaml' --include='*.yml' \
    --exclude-dir=.git --exclude-dir=out --exclude-dir=secrets 2>/dev/null | sort -u || true
)
for chart_file in "${charts[@]}"; do
  chart_dir=${chart_file#./}
  chart_dir=${chart_dir%/*}
  output="$TMP_DIR/helm-${#RESULT_TARGETS[@]}.yaml"
  log="$TMP_DIR/helm-${#RESULT_TARGETS[@]}.log"
  values_args=()
  while IFS= read -r values_file; do
    [[ ${values_file##*/} == values.yaml ]] || values_args+=(-f "$values_file")
  done < <(find "$chart_dir" -maxdepth 1 -type f \( -name 'values*.yaml' -o -name 'values*.yml' \) | sort)
  if ! command -v helm >/dev/null 2>&1; then
    record "helm:$chart_dir" FAIL "helm is not installed"
  elif ! helm template ci-render-check "$chart_dir" "${values_args[@]}" >"$output" 2>"$log"; then
    cat "$log" >&2
    record "helm:$chart_dir" FAIL "render failed"
  elif ! validate_rendered "$output" >"$log" 2>&1; then
    cat "$log" >&2
    record "helm:$chart_dir" FAIL "schema validation failed"
  else
    cat "$log"
    record "helm:$chart_dir" PASS "rendered and validated"
  fi
done
for chart in "${remote_charts[@]}"; do
  record "helm:$chart" SKIP "remote OCI chart"
done

mapfile -t templates < <(
  find . -type f \( -name '*.yaml.tmpl' -o -name '*.yml.tmpl' \) \
    -not -path './.git/*' -not -path './out/*' -not -path './secrets/*' | sort
)
for template in "${templates[@]}"; do
  output="$TMP_DIR/template-${#RESULT_TARGETS[@]}.yaml"
  sed -E 's/\$\{[A-Za-z_][A-Za-z0-9_]*\}/ci-example/g' "$template" >"$output"
  if yamllint -d '{extends: default, rules: {line-length: disable}}' "$output"; then
    record "template:${template#./}" PASS "dummy values rendered; YAML valid"
  else
    record "template:${template#./}" FAIL "rendered YAML lint failed"
  fi
done

mapfile -t yaml_files < <(
  find . -type f \( -name '*.yaml' -o -name '*.yml' -o -name '*.yaml.tmpl' -o -name '*.yml.tmpl' \) \
    -not -path './.git/*' -not -path './out/*' -not -path './secrets/*' | sort
)
if ((${#yaml_files[@]} == 0)); then
  record yamllint PASS "no YAML files found"
elif [[ -f .yamllint ]]; then
  if yamllint -c .yamllint "${yaml_files[@]}"; then
    record yamllint PASS "all repository YAML"
  else
    record yamllint FAIL "repository YAML lint failed"
  fi
elif yamllint -d '{extends: default, rules: {line-length: disable}}' "${yaml_files[@]}"; then
  record yamllint PASS "all repository YAML"
else
  record yamllint FAIL "repository YAML lint failed"
fi

if ((${#kustomizations[@]} == 0)); then
  record kustomize SKIP "no local kustomizations"
fi
if ((${#charts[@]} == 0 && ${#remote_charts[@]} == 0)); then
  record helm SKIP "no local or remote OCI charts"
fi

printf '\n%-55s %-6s %s\n' TARGET RESULT DETAIL
printf '%-55s %-6s %s\n' '-------------------------------------------------------' '------' '------'
for i in "${!RESULT_TARGETS[@]}"; do
  printf '%-55s %-6s %s\n' "${RESULT_TARGETS[$i]}" "${RESULT_STATES[$i]}" "${RESULT_DETAILS[$i]}"
done

((FAILURES == 0))
