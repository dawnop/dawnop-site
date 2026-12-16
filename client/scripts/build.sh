#!/usr/bin/env bash
# Cross-compiles dawnnet for every shipped platform into client/dist/ and writes
# dist/SHA256SUMS. Needs the bundles from fetch-easytier.sh. Pure Go
# (CGO_ENABLED=0), so one host builds all targets.
#
# usage: client/scripts/build.sh [version]
#
# The version defaults to the contents of client/VERSION, the single source of
# truth: CI builds with it, and scripts/check-client-version.sh makes CI fail if
# the download page (frontend/src/utils/dawnnet.js) names a different one. The
# binary reports exactly that string, with no commit suffix, so what a release
# ships is what the page advertises. An explicit argument overrides it, for
# ad-hoc builds (e.g. "dev-<sha>").
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
client="$(cd "$here/.." && pwd)"
version="${1:-$(tr -d '[:space:]' <"$client/VERSION")}"
[ -n "$version" ] || { echo "empty version" >&2; exit 1; }
dist="$client/dist"
rm -rf "$dist"
mkdir -p "$dist"
cd "$client"

targets=(linux/amd64 linux/arm64 darwin/amd64 darwin/arm64 windows/amd64)
for t in "${targets[@]}"; do
  goos="${t%/*}"
  goarch="${t#*/}"
  ext=""
  [ "$goos" = windows ] && ext=".exe"
  out="$dist/dawnnet-$goos-$goarch$ext"
  echo "building $out"
  CGO_ENABLED=0 GOOS="$goos" GOARCH="$goarch" \
    go build -trimpath -ldflags "-s -w -X main.version=$version" -o "$out" .
done

(cd "$dist" && sha256sum dawnnet-* >SHA256SUMS && cat SHA256SUMS)
