#!/usr/bin/env bash
# Resolve every Maven artifact CI needs into the coursier cache, retrying with
# backoff, so a transient Maven Central answer (HTTP 429) costs a few seconds
# here instead of reddening whichever job first needs the artifact.
#
# Only a cache MISS runs this. It builds a throwaway project through `dawn`
# itself, so resolution and checksum verification are the same code path the
# real builds use; the shipped driver's sha256 is still pinned in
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
prefetch() {
  local name="$1" coord="$2" dir="$work/$1" delay=5 attempt
  mkdir -p "$dir/src"
  printf 'schema = 1\nname = "prefetch"\n\n[java-deps]\n%s = "%s"\n' "$name" "$coord" >"$dir/dawn.toml"
  echo 'pub fn main() -> Unit !io = println("ok")' >"$dir/src/main.dawn"
  for attempt in 1 2 3 4 5 6; do
    if "$dawn" build "$dir" -o "$dir/out/p.jar" >"$dir/log" 2>&1; then
      echo "prefetched $coord (attempt $attempt)"
      return 0
    fi
    tail -3 "$dir/log" >&2
    echo "prefetch of $coord failed (attempt $attempt); retrying in ${delay}s" >&2
    sleep "$delay"
    delay=$((delay * 2))
  done
  echo "prefetch of $coord failed after 6 attempts" >&2
  return 1
}

prefetch current "$cur"
prefetch obsolete "org.xerial:sqlite-jdbc:3.36.0.3"
