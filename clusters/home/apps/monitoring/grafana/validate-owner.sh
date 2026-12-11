#!/bin/sh
set -eu

# Pocket ID subjects are UUIDs; reject input that could alter the JMESPath rule.
OIDC_OWNER_SUB=${OIDC_OWNER_SUB:-}
if [ "${#OIDC_OWNER_SUB}" -ne 36 ] || ! printf '%s\n' "$OIDC_OWNER_SUB" | grep -Eq '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'; then
    echo 'OIDC_OWNER_SUB must be the owner account UUID from Pocket ID' >&2
    exit 1
fi
