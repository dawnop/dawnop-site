#!/usr/bin/env bash
# Downloads the pinned EasyTier release, verifies every archive against the
# SHA-256 pinned below, and stores the files dawnnet bundles (gzip-compressed)
# under internal/et/bin/<goos>_<goarch>/ for go:embed. Nothing downloaded is
# committed; EasyTier does not publish checksums, so these were computed from
# the official release assets when the version was pinned.
#
# usage: client/scripts/fetch-easytier.sh [goos_goarch ...]   (default: all)
# env:   DAWNNET_CACHE  download cache directory (default: client/.cache)
#
# Bumping the version: change VERSION, download each archive once, recompute the
# sha256 values below, and update THIRD_PARTY/EasyTier.md.
set -euo pipefail

VERSION="v2.6.4"
BASE="https://github.com/EasyTier/EasyTier/releases/download/${VERSION}"

# goos_goarch|archive platform name|sha256 of easytier-<name>-<version>.zip
PLATFORMS=(
  "linux_amd64|linux-x86_64|61b659eaedba658fa66fe47d17e1426cdd77e5d02fa15fed447bb4357c09dfd6"
  "linux_arm64|linux-aarch64|f533ec25a7ea714e09f645615012200278058525795cc3bb690ff011aec1a70f"
  "darwin_amd64|macos-x86_64|89fc28a6e6995259d76ce3f11775220e8a21c760e94df91a6a9db30a69b6982e"
  "darwin_arm64|macos-aarch64|4be1882d1aa36d31c1d6ba0596f2cf8a097e371f8da124212324b2e0f8df7e4b"
  "windows_amd64|windows-x86_64|27af91e270e554709b048bd32327fefd2dfce5062ae1e8701af7550c6f525f84"
)

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
client="$(cd "$here/.." && pwd)"
cache="${DAWNNET_CACHE:-$client/.cache}"
mkdir -p "$cache"

want=("$@")

wanted() {
  [ ${#want[@]} -eq 0 ] && return 0
  local w
  for w in "${want[@]}"; do [ "$w" = "$1" ] && return 0; done
  return 1
}

for entry in "${PLATFORMS[@]}"; do
  IFS='|' read -r goplat name sha <<<"$entry"
  wanted "$goplat" || continue

  out="$client/internal/et/bin/$goplat"
  stamp="$out/.stamp"
  if [ -f "$stamp" ] && [ "$(cat "$stamp")" = "$VERSION $sha" ]; then
    echo "$goplat: up to date"
    continue
  fi

  zip="$cache/easytier-$name-$VERSION.zip"
  if [ ! -f "$zip" ] || ! echo "$sha  $zip" | sha256sum -c --status -; then
    echo "$goplat: downloading $name"
    curl -fsSL --retry 3 -o "$zip.part" "$BASE/easytier-$name-$VERSION.zip"
    mv "$zip.part" "$zip"
  fi
  if ! echo "$sha  $zip" | sha256sum -c --status -; then
    echo "$goplat: sha256 mismatch for $zip (expected $sha, got $(sha256sum "$zip" | cut -d' ' -f1))" >&2
    rm -f "$zip"
    exit 1
  fi

  # Extract into a fresh private directory; the archive is treated as data.
  tmp="$(mktemp -d)"
  unzip -q "$zip" -d "$tmp"
  src="$tmp/easytier-$name"
  rm -rf "$out"
  mkdir -p "$out"
  n=0
  for f in easytier-core easytier-core.exe easytier-cli easytier-cli.exe wintun.dll Packet.dll; do
    if [ -f "$src/$f" ]; then
      # -n: no name/mtime in the header, so the output is reproducible.
      gzip -9 -n -c "$src/$f" >"$out/$f.gz"
      n=$((n + 1))
    fi
  done
  rm -rf "$tmp"
  if [ ! -f "$out/easytier-core.gz" ] && [ ! -f "$out/easytier-core.exe.gz" ]; then
    echo "$goplat: easytier-core missing from archive" >&2
    exit 1
  fi
  echo "$VERSION $sha" >"$stamp"
  echo "$goplat: bundled $n files"
done
