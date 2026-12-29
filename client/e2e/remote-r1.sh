#!/usr/bin/env bash
# End-to-end check of remote control by code (R1), with the real backend:
#
#   dawnnet remote CODE --> backend (/api/net/remote/*) <-- dawnnet connect CODE
#          \________ derper on 127.0.0.1 (relay) ________/
#
# A disposable site (the contract fixture database, relay settings pointing at a
# local derper) is started from the built jar; the administrator's side (issue a
# code, set the ssh keys, list and force-close sessions) goes through the admin
# API. Then:
#   remote CODE publishes, the admin list shows it (and not its address),
#   connect CODE finds it, ssh exec and a 10 MiB sftp round trip work,
#   heartbeats keep last_seen moving,
#   connect --name picks among several, an unknown name is refused,
#   a force close from the admin makes remote exit by itself,
#   a clean exit (SIGTERM) removes the session at once,
#   a relay with a wrong pin or a closed port makes remote refuse before it
#   registers (the code keeps all its uses),
#   connect pins the ssh host key the remote published.
#
# usage: client/e2e/remote-r1.sh [path-to-dawnnet]
# env:   JAR  the backend jar (default backend-dawn/backend-dawn.jar, lib/ beside it)
# Needs java 21, ssh, sftp, openssl, python3 and the Go toolchain (derper and
# dawnnet are built at the versions pinned in client/go.mod).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
client="$(cd "$here/.." && pwd)"
repo="$(cd "$client/.." && pwd)"
jar="${JAR:-$repo/backend-dawn/backend-dawn.jar}"
work="$(mktemp -d)"
pids=()
cleanup() {
  for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done
  wait 2>/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }
step() { echo "== $*"; }
free_port() {
  python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'
}
ctl() { python3 "$here/r1ctl.py" "$@"; }
admin() { ctl admin "$base" "$@"; }

# wait_for FILE PATTERN SECONDS: wait until FILE has a line matching PATTERN.
wait_for() {
  for _ in $(seq 1 $(($3 * 10))); do
    grep -q "$2" "$1" 2>/dev/null && return 0
    sleep 0.1
  done
  return 1
}
# wait_exit PID SECONDS: true if PID is gone within SECONDS.
wait_exit() {
  for _ in $(seq 1 $(($2 * 10))); do
    kill -0 "$1" 2>/dev/null || { wait "$1" 2>/dev/null || true; return 0; }
    sleep 0.1
  done
  return 1
}
# field JSON-EXPR: evaluate a python expression on the admin list ("d").
field() { admin remotes | python3 -c "import json,sys; d=json.load(sys.stdin)['items']; print($1)"; }

[ -f "$jar" ] || fail "no backend jar at $jar (build it, or set JAR)"
bin="${1:-}"
if [ -z "$bin" ]; then
  bin="$work/dawnnet"
  (cd "$client" && CGO_ENABLED=0 go build -o "$bin" .)
fi
[ -x "$bin" ] || fail "no executable at $bin"

step "build derper at the pinned tailscale.com version"
tsver="$(awk '$1=="tailscale.com"{print $2}' "$client/go.mod")"
[ -n "$tsver" ] || fail "tailscale.com not in go.mod"
(cd "$work" && GOBIN="$work" go install "tailscale.com/cmd/derper@$tsver")

step "keys and a self-signed relay certificate"
ssh-keygen -q -t ed25519 -N '' -f "$work/agent"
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

step "start the backend with the relay configured"
port="$(free_port)"
base="http://127.0.0.1:$port"
envf="$(ctl prepare "$work" "$port" 127.0.0.1 "$dport" "$pin" "$sport" "$jar")"
TZ=UTC DAWNOP_ENV="$envf" java -jar "$jar" >"$work/backend.log" 2>&1 &
pids+=($!)
for _ in $(seq 1 300); do
  curl -fs --noproxy '*' "$base/api/health" >/dev/null 2>&1 && break
  sleep 0.2
done
curl -fs --noproxy '*' "$base/api/health" >/dev/null || { tail -n 30 "$work/backend.log" >&2; fail "backend did not come up"; }

step "the administrator sets the ssh keys and issues a code (3 uses)"
admin keys "$work/agent.pub"
code="$(admin issue 3)"
echo "   code $code"
sshopts=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null
  -o IdentitiesOnly=yes -o BatchMode=yes -o LogLevel=ERROR)
who="$(id -un)"
srv=(--server "$base")

step "remote CODE publishes this machine"
"$bin" remote "$code" "${srv[@]}" --name box-a >"$work/remote.out" 2>"$work/remote.err" &
rpid=$!
pids+=("$rpid")
wait_for "$work/remote.out" '^published' 60 || { cat "$work/remote.err" "$work/remote.out" >&2; fail "remote never published"; }
[ "$(field 'len(d)')" = 1 ] || fail "expected one session in the admin list"
[ "$(field 'd[0]["name"]')" = box-a ] || fail "session name"
[ "$(field 'd[0]["status"]')" = active ] || fail "session not active"
[ "$(field 'd[0]["token_prefix"]')" = "${code:0:4}" ] || fail "token prefix is not the code's first four"
if admin remotes | grep -q '"address"'; then fail "the admin list leaks the address"; fi
if grep -q 'address    :' "$work/remote.out"; then fail "remote printed the address in code mode"; fi
seen0="$(field 'd[0]["last_seen"]')"

step "connect without --name refuses the only remote when not on a terminal"
if "$bin" connect "$code" "${srv[@]}" --listen "127.0.0.1:$(free_port)" </dev/null >/dev/null 2>"$work/noname.err"; then
  fail "connect picked the only remote without --name"
fi
grep -q -- '--name' "$work/noname.err" || { cat "$work/noname.err" >&2; fail "refusal did not mention --name"; }

step "connect CODE --name finds it by the same code"
lport="$(free_port)"
"$bin" connect "$code" "${srv[@]}" --name box-a --listen "127.0.0.1:$lport" >"$work/connect.out" 2>"$work/connect.err" &
cpid=$!
pids+=("$cpid")
wait_for "$work/connect.out" '^ready\.' 60 || { cat "$work/connect.err" "$work/remote.err" >&2; fail "connect never became ready"; }
grep -q '^remote     : box-a' "$work/connect.out" || fail "connect did not say which remote it chose"

step "ssh exec"
out="$(timeout 30 ssh -p "$lport" "${sshopts[@]}" -i "$work/agent" -o "User=$who" 127.0.0.1 'echo r1-ok' || true)"
if [ "$out" != r1-ok ]; then
  echo "--- connect.err"; cat "$work/connect.err"; echo "--- remote.err"; cat "$work/remote.err"
  fail "unexpected exec output: $out"
fi

step "a relay that cannot be trusted: remote refuses, publishes nothing, spends nothing"
badcode="$(admin issue 2)"
badpin="sha256-raw:$(printf '0%.0s' $(seq 1 64))"
if timeout 90 "$bin" remote "$badcode" "${srv[@]}" --name bad-pin --derp "127.0.0.1:$dport" \
  --derp-stun-port "$sport" --derp-cert-pin "$badpin" >"$work/badpin.out" 2>"$work/badpin.err"; then
  fail "remote with a wrong relay pin succeeded"
fi
grep -q 'check --derp-cert-pin' "$work/badpin.err" || { cat "$work/badpin.err" >&2; fail "wrong pin was not explained"; }
if grep -q '^published' "$work/badpin.out"; then fail "remote published through an untrusted relay"; fi
[ "$(admin used "$badcode")" = 0 ] || fail "the wrong-pin attempt spent a use of the code"
deadport="$(free_port)"
if timeout 90 "$bin" remote "$badcode" "${srv[@]}" --name dead-port --derp "127.0.0.1:$deadport" \
  --derp-stun-port "$sport" --derp-cert-pin "$pin" >"$work/deadport.out" 2>"$work/deadport.err"; then
  fail "remote with a closed relay port succeeded"
fi
grep -q 'relay' "$work/deadport.err" || { cat "$work/deadport.err" >&2; fail "closed relay port was not explained"; }
[ "$(admin used "$badcode")" = 0 ] || fail "the closed-port attempt spent a use of the code"
[ "$(field 'len([x for x in d if x["name"] in ("bad-pin","dead-port")])')" = 0 ] || fail "a failed remote left a session"

step "the ssh host key is pinned by connect"
kh="$(grep -o 'UserKnownHostsFile="[^"]*"' "$work/connect.out" | head -1 | sed 's/^UserKnownHostsFile="//; s/"$//')"
[ -n "$kh" ] && [ -f "$kh" ] || { cat "$work/connect.out" >&2; fail "connect printed no known_hosts file"; }
grep -q '^host key   : SHA256:' "$work/connect.out" || fail "connect did not show the published host key fingerprint"
pinopts=(-o StrictHostKeyChecking=yes -o IdentitiesOnly=yes -o BatchMode=yes -o LogLevel=ERROR)
[ "$(timeout 30 ssh -p "$lport" "${pinopts[@]}" -o "UserKnownHostsFile=$kh" -i "$work/agent" -o "User=$who" 127.0.0.1 'echo pinned-ok' || true)" = pinned-ok ] || fail "ssh with the pinned host key failed"
# a different key for the same endpoint must be refused
sed 's/ssh-ed25519 .*/ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA/' "$kh" >"$work/kh-other"
if timeout 30 ssh -p "$lport" "${pinopts[@]}" -o "UserKnownHostsFile=$work/kh-other" -i "$work/agent" -o "User=$who" 127.0.0.1 'echo no' >/dev/null 2>&1; then
  fail "ssh accepted a host key that is not the published one"
fi

step "sftp 10 MiB up and down, sha256 compared"
head -c $((10 * 1024 * 1024)) /dev/urandom >"$work/blob"
printf 'put %s %s\nget %s %s\n' "$work/blob" "$work/up" "$work/up" "$work/down" >"$work/batch"
timeout 120 sftp -P "$lport" "${sshopts[@]}" -i "$work/agent" -b "$work/batch" -o "User=$who" 127.0.0.1 >/dev/null
a="$(sha256sum <"$work/blob")"
[ "$a" = "$(sha256sum <"$work/up")" ] || fail "uploaded file differs"
[ "$a" = "$(sha256sum <"$work/down")" ] || fail "downloaded file differs"

step "a second remote under the same code; connect needs --name to choose"
"$bin" remote "$code" "${srv[@]}" --name box-b >"$work/remote2.out" 2>"$work/remote2.err" &
r2pid=$!
pids+=("$r2pid")
wait_for "$work/remote2.out" '^published' 60 || { cat "$work/remote2.err" >&2; fail "second remote never published"; }
if "$bin" connect "$code" "${srv[@]}" --listen "127.0.0.1:$(free_port)" >"$work/amb.out" 2>"$work/amb.err"; then
  fail "connect without --name succeeded with two remotes up"
fi
if ! { grep -q '^  box-a$' "$work/amb.err" && grep -q '^  box-b$' "$work/amb.err"; }; then
  cat "$work/amb.err" >&2
  fail "connect did not list both remotes"
fi
if "$bin" connect "$code" "${srv[@]}" --name nope --listen "127.0.0.1:$(free_port)" >/dev/null 2>"$work/nope.err"; then
  fail "connect --name nope succeeded"
fi
l2="$(free_port)"
"$bin" connect "$code" "${srv[@]}" --name box-b --listen "127.0.0.1:$l2" >"$work/connect2.out" 2>"$work/connect2.err" &
pids+=($!)
wait_for "$work/connect2.out" '^ready\.' 60 || { cat "$work/connect2.err" >&2; fail "connect --name box-b never became ready"; }
[ "$(timeout 30 ssh -p "$l2" "${sshopts[@]}" -i "$work/agent" -o "User=$who" 127.0.0.1 'echo b-ok' || true)" = b-ok ] || fail "ssh to box-b"

step "the code is used up (3 uses: two remotes, and one more is the last)"
"$bin" remote "$code" "${srv[@]}" --name box-c >"$work/remote3.out" 2>"$work/remote3.err" &
r3pid=$!
pids+=("$r3pid")
wait_for "$work/remote3.out" '^published' 60 || { cat "$work/remote3.err" >&2; fail "third remote never published"; }
"$bin" remote "$code" "${srv[@]}" --name box-d >"$work/remote4.out" 2>"$work/remote4.err" && fail "a fourth remote was admitted on a spent code"
grep -q 'used up\|410' "$work/remote4.err" || { cat "$work/remote4.err" >&2; fail "spent code was not explained"; }
kill -TERM "$r3pid"
wait_exit "$r3pid" 10 || fail "third remote ignored SIGTERM"

step "heartbeats move last_seen (the period is 20 s)"
moved=""
for _ in $(seq 1 30); do
  now="$(field 'next(x["last_seen"] for x in d if x["name"]=="box-a")')"
  if [ "$now" -gt "$seen0" ]; then moved=1; break; fi
  sleep 1
done
[ -n "$moved" ] || fail "last_seen of box-a never moved"

step "force close from the admin: box-a exits by itself"
id="$(field 'next(x["id"] for x in d if x["name"]=="box-a")')"
admin close "$id"
wait_exit "$rpid" 40 || { cat "$work/remote.err" >&2; fail "remote still running 40 s after a force close"; }
grep -q 'the server ended this session' "$work/remote.out" || fail "remote did not say the server ended the session"
[ "$(field 'len([x for x in d if x["name"]=="box-a"])')" = 0 ] || fail "closed session still listed"
kill "$cpid" 2>/dev/null || true

step "a clean exit removes the session at once"
kill -TERM "$r2pid"
wait_exit "$r2pid" 10 || fail "box-b ignored SIGTERM"
[ "$(field 'len(d)')" = 0 ] || fail "a session is still listed after remote exited cleanly"

step "nothing left to connect to"
if "$bin" connect "$code" "${srv[@]}" --listen "127.0.0.1:$(free_port)" >/dev/null 2>"$work/none.err"; then
  fail "connect succeeded with nothing online"
fi
grep -q 'no remote is online' "$work/none.err" || { cat "$work/none.err" >&2; fail "unexpected message with nothing online"; }

step "a default 1-use code works end to end: remote exhausts it, connect still connects"
onecode="$(admin issue 1)"
"$bin" remote "$onecode" "${srv[@]}" --name box-one >"$work/one-remote.out" 2>"$work/one-remote.err" &
one_rpid=$!
pids+=("$one_rpid")
wait_for "$work/one-remote.out" '^published' 60 || { cat "$work/one-remote.err" "$work/one-remote.out" >&2; fail "1-use remote never published"; }
[ "$(admin used "$onecode")" = 1 ] || fail "1-use code did not record 1 use"
l3="$(free_port)"
"$bin" connect "$onecode" "${srv[@]}" --name box-one --listen "127.0.0.1:$l3" >"$work/one-connect.out" 2>"$work/one-connect.err" &
one_cpid=$!
pids+=("$one_cpid")
wait_for "$work/one-connect.out" '^ready\.' 60 || { cat "$work/one-connect.err" "$work/one-remote.err" >&2; fail "connect failed on an exhausted 1-use code"; }
[ "$(timeout 30 ssh -p "$l3" "${sshopts[@]}" -i "$work/agent" -o "User=$who" 127.0.0.1 'echo one-use-ok' || true)" = one-use-ok ] || fail "ssh over 1-use code failed"
kill "$one_cpid" 2>/dev/null || true
kill -TERM "$one_rpid"
wait_exit "$one_rpid" 10 || fail "box-one ignored SIGTERM"

echo "ALL OK"
