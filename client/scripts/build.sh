#!/usr/bin/env bash
# Cross-compiles dawnnet for every shipped platform into client/dist/ and writes
# dist/SHA256SUMS. Needs the bundles from fetch-easytier.sh. Pure Go
# (CGO_ENABLED=0), so one host builds all targets.
#
# usage: client/scripts/build.sh [version]    (default: "dev")
set -euo pipefail

version="${1:-dev}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
client="$(cd "$here/.." && pwd)"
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
