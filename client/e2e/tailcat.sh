#!/usr/bin/env bash
# End-to-end check of the Tailcat prototype (dawnnet remote / connect) on one
# machine, through a real derper that listens on 127.0.0.1 only:
#
#   remote -> derper <- connect <- ssh / sftp
#
# Checks: ssh exec, a 10 MiB sftp round trip with matching sha256, a stranger's
# ssh key being refused, and the address dying with the remote process.
#
# usage: client/e2e/tailcat.sh [path-to-dawnnet]
#
# Without an argument it builds dawnnet (-tags noembed, no EasyTier bundle
# needed). derper is built at the tailscale.com version pinned in go.mod. Set
# FORCE_DERP=1 to forbid direct paths so all traffic goes through the relay.
# Everything lives in a temp dir that is removed on exit.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
client="$(cd "$here/.." && pwd)"
work="$(mktemp -d)"
pids=()
cleanup() {
  for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done
  wait 2>/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT

# wait_ready OUTFILE: wait until a connect process printed "ready".
wait_ready() {
  for _ in $(seq 1 300); do
    grep -q '^ready\.' "$1" 2>/dev/null && return 0
    sleep 0.1
  done
  return 1
}

fail() { echo "FAIL: $*" >&2; exit 1; }
step() { echo "== $*"; }

free_port() {
  python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'
}

bin="${1:-}"
if [ -z "$bin" ]; then
  bin="$work/dawnnet"
  (cd "$client" && CGO_ENABLED=0 go build -tags noembed -o "$bin" .)
fi
[ -x "$bin" ] || fail "no executable at $bin"

step "build derper at the pinned tailscale.com version"
tsver="$(awk '$1=="tailscale.com"{print $2}' "$client/go.mod")"
[ -n "$tsver" ] || fail "tailscale.com not in go.mod"
(cd "$work" && GOBIN="$work" go install "tailscale.com/cmd/derper@$tsver")

step "keys and a self-signed relay certificate"
ssh-keygen -q -t ed25519 -N '' -f "$work/agent"
ssh-keygen -q -t ed25519 -N '' -f "$work/stranger"
mkdir "$work/certs"
openssl req -x509 -newkey ed25519 -nodes -days 1 -subj "/CN=127.0.0.1" \
  -addext "subjectAltName=IP:127.0.0.1" \
  -keyout "$work/certs/127.0.0.1.key" -out "$work/certs/127.0.0.1.crt" 2>/dev/null

step "start derper on 127.0.0.1 only"
dport="$(free_port)"
sport="$(free_port)"
"$work/derper" -c "$work/derper.conf" -certmode manual -certdir "$work/certs" \
  -hostname 127.0.0.1 -a "127.0.0.1:$dport" -http-port -1 -stun-port "$sport" \
  >"$work/derper.log" 2>&1 &
pids+=($!)
pin=""
for _ in $(seq 1 50); do
  pin="$(grep -o 'sha256-raw:[0-9a-f]*' "$work/derper.log" | head -1 || true)"
  [ -n "$pin" ] && break
  sleep 0.2
done
[ -n "$pin" ] || { cat "$work/derper.log" >&2; fail "derper did not report its certificate pin"; }
relay=(--derp "127.0.0.1:$dport" --derp-cert-pin "$pin" --derp-stun-port "$sport")

if [ "${FORCE_DERP:-}" = 1 ]; then export TS_DEBUG_ALWAYS_USE_DERP=1; fi

step "start remote"
"$bin" remote --authorized-keys "$work/agent.pub" "${relay[@]}" >"$work/remote.out" 2>"$work/remote.err" &
rpid=$!
pids+=("$rpid")
addr=""
for _ in $(seq 1 100); do
  addr="$(sed -n 's/^address    : //p' "$work/remote.out")"
  [ -n "$addr" ] && break
  sleep 0.2
done
[ -n "$addr" ] || { cat "$work/remote.err" >&2; fail "remote printed no address"; }

step "start connect"
lport="$(free_port)"
"$bin" connect "$addr" --listen "127.0.0.1:$lport" >"$work/connect.out" 2>"$work/connect.err" &
cpid=$!
pids+=("$cpid")
wait_ready "$work/connect.out" || { cat "$work/connect.err" >&2; fail "connect never became ready"; }
# "ready" means the port accepts connections right now (no Connection refused).
python3 -c 'import socket,sys; socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=5).close()' "$lport" \
  || fail "port refused a connection right after ready"
for _ in $(seq 1 100); do
  grep -q '^\[path\] ' "$work/connect.out" && break
  sleep 0.1
done
grep -q '^\[path\] ' "$work/connect.out" || fail "connect printed no path status line"
step "connect path line: $(grep '^\[path\] ' "$work/connect.out" | head -1)"
grep -q 'wg: \|magicsock' "$work/connect.err" "$work/remote.err" && fail "tailscale internals leaked into default output"

sshopts=(-p "$lport" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null
  -o IdentitiesOnly=yes -o BatchMode=yes -o LogLevel=ERROR)
who="$(id -un)"

step "ssh exec with the authorized key"
# No retry: a stalled first handshake used to be papered over here. The cause
# found so far (the address was handed out before the server had picked its
# relay, so early packets were dropped) is fixed in tcnet.Start; if this ever
# stalls again, the logs below are the evidence.
out="$(timeout 30 ssh "${sshopts[@]}" -i "$work/agent" -o "User=$who" 127.0.0.1 'echo tailcat-ok' || true)"
if [ "$out" != tailcat-ok ]; then
  echo "--- connect.err" >&2
  cat "$work/connect.err" >&2
  echo "--- remote.err" >&2
  cat "$work/remote.err" >&2
  fail "unexpected exec output: $out"
fi

step "sftp 10 MiB up and down, sha256 compared"
head -c $((10 * 1024 * 1024)) /dev/urandom >"$work/blob"
printf 'put %s %s\nget %s %s\n' "$work/blob" "$work/up" "$work/up" "$work/down" >"$work/batch"
start=$(date +%s.%N)
timeout 120 sftp -P "$lport" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
  -o IdentitiesOnly=yes -o BatchMode=yes -o LogLevel=ERROR -i "$work/agent" \
  -b "$work/batch" -o "User=$who" 127.0.0.1 >/dev/null
end=$(date +%s.%N)
a="$(sha256sum <"$work/blob")"
[ "$a" = "$(sha256sum <"$work/up")" ] || fail "uploaded file differs"
[ "$a" = "$(sha256sum <"$work/down")" ] || fail "downloaded file differs"
echo "   20 MiB moved in $(python3 -c "print(round($end - $start, 2))") s"

step "remote reports the path too"
for _ in $(seq 1 150); do
  grep -q '^\[path\] ' "$work/remote.out" && break
  sleep 0.1
done
grep '^\[path\] ' "$work/remote.out" | head -1 || fail "remote printed no path status line"
if [ "${FORCE_DERP:-}" = 1 ]; then
  grep -q 'DERP' "$work/remote.out" "$work/connect.out" || fail "forced DERP but no status line says DERP"
fi

step "a key the remote was not given is refused"
if timeout 60 ssh "${sshopts[@]}" -i "$work/stranger" -o "User=$who" 127.0.0.1 true 2>/dev/null; then
  fail "stranger key was accepted"
fi

# wait_exit PID SECONDS: true if PID is gone within SECONDS.
wait_exit() {
  for _ in $(seq 1 $(($2 * 10))); do
    kill -0 "$1" 2>/dev/null || { wait "$1" 2>/dev/null || true; return 0; }
    sleep 0.1
  done
  return 1
}

step "connect exits promptly on SIGTERM while an ssh session is live"
timeout 60 ssh "${sshopts[@]}" -i "$work/agent" -o "User=$who" 127.0.0.1 'sleep 60' 2>/dev/null &
spid=$!
pids+=("$spid")
sleep 2
kill -TERM "$cpid"
wait_exit "$cpid" 5 || fail "connect still running 5 s after SIGTERM with a live session"
kill "$spid" 2>/dev/null || true

step "remote exits promptly on SIGTERM while an ssh session is live"
lport3="$(free_port)"
"$bin" connect "$addr" --listen "127.0.0.1:$lport3" >"$work/connect3.out" 2>"$work/connect3.err" &
pids+=($!)
wait_ready "$work/connect3.out" || fail "connect3 never became ready"
timeout 60 ssh -p "$lport3" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
  -o IdentitiesOnly=yes -o BatchMode=yes -o LogLevel=ERROR -i "$work/agent" -o "User=$who" 127.0.0.1 'sleep 60' 2>/dev/null &
pids+=($!)
sleep 2
kill -TERM "$rpid"
wait_exit "$rpid" 5 || fail "remote still running 5 s after SIGTERM with a live session"

step "the address dies with the remote process"
lport2="$(free_port)"
"$bin" connect "$addr" --listen "127.0.0.1:$lport2" >"$work/connect2.out" 2>"$work/connect2.err" &
pids+=($!)
sleep 1
if timeout 25 ssh -p "$lport2" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
  -o IdentitiesOnly=yes -o BatchMode=yes -o LogLevel=ERROR -i "$work/agent" -o "User=$who" 127.0.0.1 true 2>/dev/null; then
  fail "ssh worked after the remote exited"
fi

echo "ALL OK"
