#!/usr/bin/env bash
# Fails when the dawnnet version on the /net download page differs from
# client/VERSION, the single source of the client's version.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
want="$(tr -d '[:space:]' <"$root/client/VERSION")"
have="$(sed -n "s/^export const DAWNNET_VERSION = '\([^']*\)'.*/\1/p" \
  "$root/frontend/src/utils/dawnnet.js")"
if [ -z "$want" ] || [ -z "$have" ]; then
  echo "could not read a version (client/VERSION='$want', dawnnet.js='$have')" >&2
  exit 1
fi
if [ "$want" != "$have" ]; then
  echo "version mismatch: client/VERSION=$want, DAWNNET_VERSION=$have" >&2
  exit 1
fi
echo "dawnnet version $want"
