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
  else
    "$dawn" build "$dir" -o "$dir/out/p.jar" >"$dir/log" 2>&1
  fi
}

prefetch() {
  local name="$1" coord="$2" delay=5 attempt
  if resolve "$name" "$coord" offline; then
    echo "cached $coord resolves offline"
    return 0
  fi
  for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if resolve "$name" "$coord" online; then
      # The cache must now hold the whole closure, not just the jar.
      if ! resolve "$name" "$coord" offline; then
        tail -3 "$work/$name-offline/log" >&2
        echo "$coord is not fully cached after download" >&2
        return 1
      fi
      echo "prefetched $coord (attempt $attempt)"
      return 0
    fi
    tail -3 "$work/$name-online/log" >&2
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
