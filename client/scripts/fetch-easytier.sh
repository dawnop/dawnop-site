#!/usr/bin/env bash
# Downloads the pinned EasyTier builds, verifies every archive against the
# SHA-256 pinned below, and stores the files dawnnet bundles (gzip-compressed)
# under internal/et/bin/<goos>_<goarch>/ for go:embed. Nothing downloaded is
# committed; EasyTier does not publish checksums, so these were computed from
# the official release assets when the version was pinned.
#
# Linux and macOS use the official archives. Windows does NOT: the official
# archive's easytier-core.exe imports Npcap's Packet.dll, which we may not
# redistribute. For Windows we use easytier-core.exe and easytier-cli.exe built
# from the unmodified upstream source without faketcp by
# .github/workflows/easytier-windows.yml and published to a release of this
# repository (build inputs: client/easytier-win.pin). wintun.dll comes from the
# official archive (WireGuard LLC, redistributable) and is checked against the
# same pinned sha256 as before.
#
# Until that release exists and its sha256 is pinned in WIN_NOFAKETCP_SHA256
# below, Windows builds embed no EasyTier: dawnnet.exe then asks for
# --easytier-bin at run time and says so. Pin the value right after the first
# run of the workflow (its job log and the release's SHA256SUMS show it).
#
# usage: client/scripts/fetch-easytier.sh [goos_goarch ...]   (default: all)
# env:   DAWNNET_CACHE         download cache directory (default: client/.cache)
#        DAWNNET_RELEASE_REPO  repository holding the Windows release
#                              (default: dawnop/dawnop-site)
#
# Bumping the version: change client/easytier-win.pin and VERSION, download each
# archive once, recompute the sha256 values below, and update THIRD_PARTY/README.md.
set -euo pipefail

VERSION="v2.6.4"
BASE="https://github.com/EasyTier/EasyTier/releases/download/${VERSION}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
client="$(cd "$here/.." && pwd)"

# Build inputs of the Windows build (ET_VERSION, RELEASE_TAG, OFFICIAL_WIN_X64_SHA256, ...).
# shellcheck source=client/easytier-win.pin
. "$client/easytier-win.pin"
if [ "$ET_VERSION" != "$VERSION" ]; then
  echo "easytier-win.pin says $ET_VERSION but this script is pinned to $VERSION" >&2
  exit 1
fi

# sha256 of easytier-windows-x86_64-nofaketcp-<version>.zip from the release
# named by RELEASE_TAG. Empty until the workflow has produced it.
WIN_NOFAKETCP_SHA256=""
WIN_ASSET="easytier-windows-x86_64-nofaketcp-${VERSION}.zip"
WIN_REPO="${DAWNNET_RELEASE_REPO:-dawnop/dawnop-site}"
WIN_URL="https://github.com/${WIN_REPO}/releases/download/${RELEASE_TAG}/${WIN_ASSET}"

# goos_goarch|archive platform name|sha256 of easytier-<name>-<version>.zip
PLATFORMS=(
  "linux_amd64|linux-x86_64|61b659eaedba658fa66fe47d17e1426cdd77e5d02fa15fed447bb4357c09dfd6"
  "linux_arm64|linux-aarch64|f533ec25a7ea714e09f645615012200278058525795cc3bb690ff011aec1a70f"
  "darwin_amd64|macos-x86_64|89fc28a6e6995259d76ce3f11775220e8a21c760e94df91a6a9db30a69b6982e"
  "darwin_arm64|macos-aarch64|4be1882d1aa36d31c1d6ba0596f2cf8a097e371f8da124212324b2e0f8df7e4b"
  "windows_amd64|windows-x86_64|${OFFICIAL_WIN_X64_SHA256}"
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
  if [ "$goplat" = windows_amd64 ]; then
    want_stamp="$want_stamp nofaketcp=${WIN_NOFAKETCP_SHA256:-unpinned}"
  fi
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
    # Only wintun.dll comes from the official archive. Its easytier-core.exe,
    # easytier-cli.exe and Packet.dll (Npcap) are deliberately left out.
    n="$(pack "$src" "$out" wintun.dll)"
    if [ -n "$WIN_NOFAKETCP_SHA256" ]; then
      wzip="$cache/$WIN_ASSET"
      download "$WIN_URL" "$wzip" "$WIN_NOFAKETCP_SHA256"
      wtmp="$(mktemp -d)"
      unzip -q "$wzip" -d "$wtmp"
      n=$((n + $(pack "$wtmp" "$out" easytier-core.exe easytier-cli.exe)))
      rm -rf "$wtmp"
      if [ ! -f "$out/easytier-core.exe.gz" ] || [ ! -f "$out/easytier-cli.exe.gz" ]; then
        echo "$goplat: the release asset lacks easytier-core.exe or easytier-cli.exe" >&2
        exit 1
      fi
    else
      echo "$goplat: WIN_NOFAKETCP_SHA256 is not pinned yet; this Windows build will not bundle EasyTier (--easytier-bin is required)"
    fi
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
