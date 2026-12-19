#!/usr/bin/env bash
set -euo pipefail

# Offline renderer for phase P5. This script intentionally never contacts RHBK.
DRY_RUN=${DRY_RUN:-1}
PROJECT=${PROJECT:-<project>}
NOTEBOOK_NAME=${NOTEBOOK_NAME:-openshell-workbench}
GATEWAY_NS=${GATEWAY_NS:-<gateway-ns>}
CLUSTER_NAME=${CLUSTER_NAME:-<cluster>}
REALM=${REALM:-<realm>}
OUTPUT=${OUTPUT:-/tmp/client-openshell-wb-${PROJECT}.json}

if [[ ${DRY_RUN} != 1 ]]; then
  echo "Refusing: phase P5 supports DRY_RUN=1 only." >&2
  exit 2
fi

for value in "$PROJECT" "$NOTEBOOK_NAME" "$GATEWAY_NS" "$CLUSTER_NAME"; do
  if [[ ! $value =~ ^[a-z0-9][a-z0-9.-]*$ && $value != \<*\> ]]; then
    echo "Invalid placeholder/name: $value" >&2
    exit 2
  fi
done

template_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/../keycloak" && pwd)
sed \
  -e '/^[[:space:]]*# \(UN\)\{0,1\}VERIFIED:/d' \
  -e "s|<project>|${PROJECT}|g" \
  -e "s|<notebook-name>|${NOTEBOOK_NAME}|g" \
  -e "s|<gateway-ns>|${GATEWAY_NS}|g" \
  -e "s|<cluster>|${CLUSTER_NAME}|g" \
  "${template_dir}/client-openshell-wb.json.tmpl" >"$OUTPUT"
jq -e . "$OUTPUT" >/dev/null

echo "Rendered client representation: $OUTPUT"
echo "DRY RUN only; review the realm client-authentication flow first (Signed JWT - Federated must be in it)."
printf '%s\n' \
  "kcadm.sh create clients -r ${REALM} -f ${OUTPUT}" \
  "CLIENT_UUID=\$(kcadm.sh get clients -r ${REALM} -q clientId=openshell-wb-${PROJECT} --fields id --format csv --noquotes)" \
  "SERVICE_USER_ID=\$(kcadm.sh get clients/\${CLIENT_UUID}/service-account-user -r ${REALM} --fields id --format csv --noquotes)" \
  "GROUP_ID=\$(kcadm.sh get groups -r ${REALM} -q search=openshell-users --fields id,name | jq -r '.[] | select(.name == \"openshell-users\") | .id')" \
  "kcadm.sh update users/\${SERVICE_USER_ID}/groups/\${GROUP_ID} -r ${REALM} -n"
echo "Do not add the service-account user to /openshell-admins."
