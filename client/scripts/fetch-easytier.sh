#!/usr/bin/env bash
# Downloads the pinned EasyTier builds, verifies every archive against the
# SHA-256 pinned below, and stores the files dawnnet bundles (gzip-compressed)
# under internal/et/bin/<goos>_<goarch>/ for go:embed. Nothing downloaded is
# committed; EasyTier does not publish checksums, so these were computed from
# the official release assets when the version was pinned.
#
# Linux and macOS bundle the official easytier-core/easytier-cli. Windows does
# NOT: the official archive's easytier-core.exe statically imports Npcap's
# Packet.dll, and the Npcap license does not allow redistribution without the
# Nmap Project's written consent (see
# agent-handoff/research-easytier-packetdll-20261215.md). An earlier plan to
# self-build a faketcp-free Windows binary in CI turned out not to work:
# v2.6.4 calls pnet::datalink::interfaces() unconditionally on Windows
# (common/network.rs), not only under the faketcp feature, so the import
# cannot be removed by a feature flag alone. Until a real fix lands (patch
# upstream, or a later EasyTier version that isolates it), Windows builds of
# dawnnet embed no EasyTier at all; only wintun.dll (WireGuard LLC, license
# permits redistribution with an application) is bundled, taken from the
# official archive. dawnnet.exe then requires --easytier-bin at run time
# (users bring their own official easytier-core.exe, which needs Npcap
# installed separately) and says so.
#
# usage: client/scripts/fetch-easytier.sh [goos_goarch ...]   (default: all)
# env:   DAWNNET_CACHE  download cache directory (default: client/.cache)
#
# Bumping the version: change VERSION, download each archive once, recompute
# the sha256 values below, and update THIRD_PARTY/README.md.
set -euo pipefail

VERSION="v2.6.4"
BASE="https://github.com/EasyTier/EasyTier/releases/download/${VERSION}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
client="$(cd "$here/.." && pwd)"

# goos_goarch|archive platform name|sha256 of easytier-<name>-<version>.zip
PLATFORMS=(
  "linux_amd64|linux-x86_64|61b659eaedba658fa66fe47d17e1426cdd77e5d02fa15fed447bb4357c09dfd6"
  "linux_arm64|linux-aarch64|f533ec25a7ea714e09f645615012200278058525795cc3bb690ff011aec1a70f"
  "darwin_amd64|macos-x86_64|89fc28a6e6995259d76ce3f11775220e8a21c760e94df91a6a9db30a69b6982e"
  "darwin_arm64|macos-aarch64|4be1882d1aa36d31c1d6ba0596f2cf8a097e371f8da124212324b2e0f8df7e4b"
  "windows_amd64|windows-x86_64|27af91e270e554709b048bd32327fefd2dfce5062ae1e8701af7550c6f525f84"
)

cache="${DAWNNET_CACHE:-$client/.cache}"
mkdir -p "$cache"

want=("$@")

wanted() {
  [ ${#want[@]} -eq 0 ] && return 0
  local w
  for w in "${want[@]}"; do [ "$w" = "$1" ] && return 0; done
  return 1
}

# download <url> <file> <sha256>: cached, verified, never trusted unverified.
download() {
  local url="$1" file="$2" sha="$3"
  if [ ! -f "$file" ] || ! echo "$sha  $file" | sha256sum -c --status -; then
    echo "downloading $url"
    curl -fsSL --retry 3 -o "$file.part" "$url"
    mv "$file.part" "$file"
  fi
  if ! echo "$sha  $file" | sha256sum -c --status -; then
    echo "sha256 mismatch for $file (expected $sha, got $(sha256sum "$file" | cut -d' ' -f1))" >&2
    rm -f "$file"
    exit 1
  fi
}

# pack <src dir> <out dir> <file>...: gzip the named files that exist.
# -n: no name/mtime in the header, so the output is reproducible.
pack() {
  local src="$1" out="$2" f n=0
  shift 2
  for f in "$@"; do
    if [ -f "$src/$f" ]; then
      gzip -9 -n -c "$src/$f" >"$out/$f.gz"
      n=$((n + 1))
    fi
  done
  echo "$n"
}

for entry in "${PLATFORMS[@]}"; do
  IFS='|' read -r goplat name sha <<<"$entry"
  wanted "$goplat" || continue

  out="$client/internal/et/bin/$goplat"
  stamp="$out/.stamp"
  want_stamp="$VERSION $sha"
  if [ -f "$stamp" ] && [ "$(cat "$stamp")" = "$want_stamp" ]; then
    echo "$goplat: up to date"
    continue
  fi

  zip="$cache/easytier-$name-$VERSION.zip"
  download "$BASE/easytier-$name-$VERSION.zip" "$zip" "$sha"

  # Extract into a fresh private directory; the archive is treated as data.
  tmp="$(mktemp -d)"
  unzip -q "$zip" -d "$tmp"
  src="$tmp/easytier-$name"
  rm -rf "$out"
  mkdir -p "$out"

  if [ "$goplat" = windows_amd64 ]; then
    # Only wintun.dll comes from the official archive. easytier-core.exe,
    # easytier-cli.exe and Packet.dll (Npcap) are deliberately left out; see
    # the file header for why. This Windows build will not bundle EasyTier
    # (--easytier-bin is required at run time).
    n="$(pack "$src" "$out" wintun.dll)"
    echo "$goplat: no EasyTier bundled (Npcap licensing, see file header); --easytier-bin is required"
  else
    n="$(pack "$src" "$out" easytier-core easytier-cli)"
    if [ ! -f "$out/easytier-core.gz" ]; then
      echo "$goplat: easytier-core missing from archive" >&2
      exit 1
    fi
  fi
  rm -rf "$tmp"
  echo "$want_stamp" >"$stamp"
  echo "$goplat: bundled $n files"
done
