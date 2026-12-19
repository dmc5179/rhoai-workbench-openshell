#!/usr/bin/env bash
set -euo pipefail

# Prints, but never executes, the gateway membership command for phase P5.
DRY_RUN=${DRY_RUN:-1}
GATEWAY=${GATEWAY:-<gateway>}
WORKSPACE=${WORKSPACE:-<project>}
SERVICE_ACCOUNT_USER_SUB=${SERVICE_ACCOUNT_USER_SUB:-<service-account-user-sub>}

if [[ ${DRY_RUN} != 1 ]]; then
  echo "Refusing: phase P5 supports DRY_RUN=1 only." >&2
  exit 2
fi

echo "Obtain the subject without exposing a token: use the RHBK realm-admin API"
echo "to read clients/<client-uuid>/service-account-user and copy its id field."
echo "Do not decode or print an access token."
printf 'openshell -g %q workspace member add --workspace %q --subject %q --role user\n' \
  "$GATEWAY" "$WORKSPACE" "$SERVICE_ACCOUNT_USER_SUB"
