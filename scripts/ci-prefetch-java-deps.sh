#!/usr/bin/env bash
# Resolve every Maven artifact CI needs into the coursier cache, retrying with
# backoff, so a transient Maven Central answer (HTTP 429) costs a few seconds
# here instead of reddening whichever job first needs the artifact.
#
# Runs on every job, hit or miss. A warm cache is proven complete first by
# resolving both coordinates with COURSIER_MODE=offline (no request to Maven
# Central is possible); only if that fails, whether the cache is empty or holds
# a jar without its parent POMs, does it go online with retries and then
# re-check offline. It builds a throwaway project through `dawn` itself, so
# resolution and checksum verification are the same code path the real builds
# use; the shipped driver's sha256 is still pinned in
# backend-dawn/app/jvm/dawn.lock and checked by the real build.
#
# Artifacts: the shipped driver (coordinate read from app/jvm/dawn.toml) and the
# obsolete 3.36.0.3 that the jdbc-init / backup-engine negative controls run.
set -euo pipefail
cd "$(dirname "$0")/.."

dawn="$(scripts/fetch-dawn.sh)"
cur="$(sed -n 's/^sqlite = "\(.*\)"$/\1/p' backend-dawn/app/jvm/dawn.toml)"
[ -n "$cur" ] || { echo "no sqlite java-dep in app/jvm/dawn.toml" >&2; exit 1; }

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# One version per artifact per project, so each coordinate gets its own.
# $3 is "offline" or "online".
resolve() {
  local name="$1" coord="$2" mode="$3" dir="$work/$1-$3"
  mkdir -p "$dir/src"
  printf 'schema = 1\nname = "prefetch"\n\n[java-deps]\n%s = "%s"\n' "$name" "$coord" >"$dir/dawn.toml"
  echo 'pub fn main() -> Unit !io = println("ok")' >"$dir/src/main.dawn"
  if [ "$mode" = offline ]; then
    COURSIER_MODE=offline "$dawn" build "$dir" -o "$dir/out/p.jar" >"$dir/log" 2>&1
  elif [ "$mode" = mirror ]; then
    COURSIER_REPOSITORIES="$mirror_repo" "$dawn" build "$dir" -o "$dir/out/p.jar" >"$dir/log" 2>&1
  else
    "$dawn" build "$dir" -o "$dir/out/p.jar" >"$dir/log" 2>&1
  fi
}

# Maven Central rate-limits GitHub runner IPs (HTTP 429), hard when every job
# starts cold. After a few failed attempts the fetch goes to a mirror instead.
# Coursier keeps a cache directory per host, so the mirror's files are copied
# under repo1.maven.org's directory; that lets the offline recheck and every
# later build (which use the default repositories) find them. A mirror is
# acceptable because it only supplies bytes: the shipped driver's sha256 is
# pinned in app/jvm/dawn.lock and checked by dawn on every build, coursier
# verifies the published checksums, and the obsolete jar is compared to its
# pin at the end of this script.
mirror_repo="https://maven-central.storage-download.googleapis.com/maven2|central"
cache_root="${COURSIER_CACHE:-$HOME/.cache/coursier/v1}/https"
adopt_mirror() {
  local from="$cache_root/maven-central.storage-download.googleapis.com/maven2"
  [ -d "$from" ] || return 0
  mkdir -p "$cache_root/repo1.maven.org/maven2"
  cp -a "$from/." "$cache_root/repo1.maven.org/maven2/"
}

prefetch() {
  local name="$1" coord="$2" delay=5 attempt mode
  if resolve "$name" "$coord" offline; then
    echo "cached $coord resolves offline"
    return 0
  fi
  for attempt in 1 2 3 4 5 6 7 8 9 10; do
    mode=online
    [ "$attempt" -le "${PREFETCH_CENTRAL_ATTEMPTS:-2}" ] || mode=mirror
    if resolve "$name" "$coord" "$mode"; then
      [ "$mode" != mirror ] || adopt_mirror
      # The cache must now hold the whole closure, not just the jar.
      if ! resolve "$name" "$coord" offline; then
        tail -3 "$work/$name-offline/log" >&2
        echo "$coord is not fully cached after download" >&2
        return 1
      fi
      echo "prefetched $coord (attempt $attempt, $mode)"
      return 0
    fi
    tail -3 "$work/$name-$mode/log" >&2
    echo "prefetch of $coord failed (attempt $attempt); retrying in ${delay}s" >&2
    # Jitter, because a cold key makes every parallel job ask at once.
    sleep $((delay + RANDOM % 15))
    [ "$delay" -ge 60 ] || delay=$((delay * 2))
  done
  echo "prefetch of $coord failed after 10 attempts" >&2
  return 1
}

prefetch current "$cur"
prefetch obsolete "org.xerial:sqlite-jdbc:3.36.0.3"

# Same pin the cache action checks on restore; a fetch may have come from a mirror.
old="$cache_root/repo1.maven.org/maven2/org/xerial/sqlite-jdbc/3.36.0.3/sqlite-jdbc-3.36.0.3.jar"
echo "af3a3376391e186a0fed63ecd414b72a882bf452667b490a0be3abf85b637d3f  $old" | sha256sum -c --quiet - ||
  { echo "sqlite-jdbc-3.36.0.3.jar does not match its pin" >&2; exit 1; }
