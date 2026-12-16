#!/usr/bin/env bash
# End-to-end check of "dawnnet join --remote" against a real EasyTier server
# node on this machine, with a fake join service in front of it.
#
#   server node  : easytier-core, secure + private mode, issues credentials
#   dawnnet      : the binary under test, embedded EasyTier, --remote
#   agent node   : a plain easytier-core with its own credential and a SOCKS5
#   control node : an easytier-core WITHOUT a port whitelist (the baseline that
#                  shows a loopback service really is exposed without one)
#
# It then proves: ssh exec through socks5 works with the authorized key, other
# keys and PTY requests fail, a non-whitelisted loopback port is unreachable
# through dawnnet but reachable through the control node, and leave cleans up.
#
# usage: client/e2e/run.sh <dawnnet binary> <easytier dir (core+cli)>
# Everything runs with timeouts and is cleaned up by pid. Uses WSL2-safe flags
# (listen on 0.0.0.0, --bind-device false).
# SC2329: every helper below is invoked indirectly, as a bare name passed to
# check()/not(), which calls "$@" — shellcheck's reachability analysis does
# not follow that, and flags each one as dead code.
# shellcheck disable=SC2317,SC2015,SC2329
set -uo pipefail

DAWNNET="$(readlink -f "${1:?dawnnet binary}")"
ET="$(readlink -f "${2:?easytier dir}")"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
W="${E2E_WORK:-$(mktemp -d)}"
mkdir -p "$W"
cd "$W" || exit 1

P_LISTEN=27010 P_RPC_SRV=27020 P_RPC_AGENT=27021 P_RPC_CTRL=27022 P_JOIN=27030
P_SOCKS_AGENT=27040 P_SOCKS_DAWNNET=27041 P_SOCKS_CTRL=27042 P_CANARY=27050 P_AGENT_SVC=27051
NET=e2enet
# dawnnet keeps its run state (and the extracted EasyTier) here, private to us.
export DAWNNET_STATE_DIR="$W/state"
# EasyTier binds a loopback SOCKS5 address to the lo device, which on some WSL2
# kernels refuses connections. The default (127.0.0.1) is what ships; on such
# hosts run with E2E_SOCKS_LISTEN=0.0.0.0 and skip the loopback-only check.
SOCKS_LISTEN="${E2E_SOCKS_LISTEN:-127.0.0.1}"
PIDS=()
fail=0

cleanup() {
  for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done
  sleep 1
  for p in "${PIDS[@]}"; do kill -9 "$p" 2>/dev/null; done
  return 0
}
trap cleanup EXIT

say() { echo "== $*"; }
check() { # check <description> <command...>
  local d="$1"
  shift
  if "$@"; then echo "PASS  $d"; else echo "FAIL  $d"; fail=1; fi
}
cli() { local port="$1"; shift; timeout 8 "$ET/easytier-cli" -p "127.0.0.1:$port" "$@"; }
cred() { cli "$P_RPC_SRV" credential generate --ttl 3600 --credential-id "$1" --allow-relay | sed -n 's/.*credential_secret: *//p'; }
vip_of() { # vip_of <rpc port> <hostname>
  cli "$1" -o json peer 2>/dev/null | python3 -I -c '
import json, sys
for p in json.load(sys.stdin):
    if p["hostname"] == sys.argv[1] and p["ipv4"]:
        print(p["ipv4"].split("/")[0])
        break
' "$2"
}
socks_connect() { # socks_connect <socks port> <host> <port>: true when it connects
  timeout 8 nc -z -w 5 -X 5 -x "127.0.0.1:$1" "$2" "$3" 2>/dev/null
}

say "server node"
timeout 300 "$ET/easytier-core" --no-tun --secure-mode true --private-mode true \
  --network-name "$NET" --network-secret e2esecret -l "tcp://0.0.0.0:$P_LISTEN" \
  --bind-device false -r "$P_RPC_SRV" --console-log-level warn \
  --credential-file "$W/creds.json" >srv.log 2>&1 &
PIDS+=($!)
sleep 3
C_DAWNNET="$(cred DEVDAWN1)"
C_AGENT="$(cred DEVAGNT1)"
C_CTRL="$(cred DEVCTRL1)"
C_DAWNNET2="$(cred DEVDAWN2)"
[ -n "$C_DAWNNET" ] && [ -n "$C_AGENT" ] && [ -n "$C_CTRL" ] || { echo "credential generate failed"; exit 1; }

ssh-keygen -q -t ed25519 -N "" -f "$W/good" -C e2e-good
ssh-keygen -q -t ed25519 -N "" -f "$W/bad" -C e2e-bad

say "fake join service"
python3 -I "$here/fakejoin.py" --port "$P_JOIN" --network "$NET" \
  --peer "tcp://127.0.0.1:$P_LISTEN" --cred "$C_DAWNNET" --cred "$C_DAWNNET2" --pubkey-file "$W/good.pub" >join.log 2>&1 &
PIDS+=($!)
for _ in $(seq 1 30); do nc -z 127.0.0.1 "$P_JOIN" 2>/dev/null && break; sleep 0.5; done

say "canary service on the dawnnet host (loopback only, not whitelisted)"
python3 -I -m http.server "$P_CANARY" --bind 127.0.0.1 --directory "$W" >canary.log 2>&1 &
PIDS+=($!)

say "dawnnet join --remote"
# Wrong code first: must be refused.
wrong_code() { ! timeout 20 "$DAWNNET" join ZZZZ-ZZZZ --server "http://127.0.0.1:$P_JOIN" --socks5 0 2>join-bad.txt && grep -q 404 join-bad.txt; }
check "wrong code refused (404)" wrong_code
timeout 200 "$DAWNNET" join abcd-efgh --server "http://127.0.0.1:$P_JOIN" --name e2e-device \
  --remote --socks5 "$P_SOCKS_DAWNNET" --socks5-listen "$SOCKS_LISTEN" --bind-device=false >dawnnet.out 2>dawnnet.err &
DAWNNET_PID=$!
PIDS+=("$DAWNNET_PID")
for _ in $(seq 1 60); do grep -q "Press Ctrl-C" dawnnet.out 2>/dev/null && break; sleep 1; done
cat dawnnet.out
check "dawnnet connected" grep -q "^connected" dawnnet.out
SSH_PORT="$(sed -n 's/^  ssh        : 127.0.0.1:\([0-9]*\).*/\1/p' dawnnet.out)"
VIP="$(sed -n 's/^  virtual IP : *//p' dawnnet.out)"
echo "ssh port $SSH_PORT, vip $VIP"
check "dawnnet printed ssh port and virtual IP" test -n "$SSH_PORT" -a -n "$VIP"
check "credential is not on easytier's command line" bash -c "! ps -eo args | grep '[e]asytier-core' | grep -q -- '$C_DAWNNET'"
loopback_only() { ss -ltn | grep -Eq "127\.0\.0\.1(%lo)?:$P_SOCKS_DAWNNET " && ! ss -ltn | grep -q "0.0.0.0:$P_SOCKS_DAWNNET "; }
[ "$SOCKS_LISTEN" = 127.0.0.1 ] && check "socks5 listens on loopback only" loopback_only

say "agent node (plain easytier, socks5)"
timeout 200 env ET_CREDENTIAL="$C_AGENT" "$ET/easytier-core" --no-tun --secure-mode true \
  --network-name "$NET" -d --no-listener --socks5 "$P_SOCKS_AGENT" --bind-device false \
  -p "tcp://127.0.0.1:$P_LISTEN" -r "$P_RPC_AGENT" --hostname agent \
  --console-log-level warn >agent.log 2>&1 &
PIDS+=($!)

say "control node (no whitelist)"
timeout 200 env ET_CREDENTIAL="$C_CTRL" "$ET/easytier-core" --no-tun --secure-mode true \
  --network-name "$NET" -d --no-listener --bind-device false --socks5 "$P_SOCKS_CTRL" \
  -p "tcp://127.0.0.1:$P_LISTEN" -r "$P_RPC_CTRL" --hostname control \
  --console-log-level warn >ctrl.log 2>&1 &
PIDS+=($!)

for _ in $(seq 1 40); do
  A_VIP="$(vip_of "$P_RPC_AGENT" e2e-device)"
  CT_VIP="$(vip_of "$P_RPC_AGENT" control)"
  [ -n "$A_VIP" ] && [ -n "$CT_VIP" ] && break
  sleep 1
done
echo "agent sees dawnnet at: $A_VIP, control at: $CT_VIP"
check "agent sees dawnnet's virtual IP" test "$A_VIP" = "$VIP"

say "ssh through the agent's socks5"
SSHO=(-o "ProxyCommand=nc -X 5 -x 127.0.0.1:$P_SOCKS_AGENT %h %p" -o StrictHostKeyChecking=no
  -o UserKnownHostsFile=/dev/null -o BatchMode=yes -o ConnectTimeout=15 -o LogLevel=ERROR
  -o IdentitiesOnly=yes -p "$SSH_PORT")
not() { ! "$@"; }
ssh_as() { local key="$1"; shift; timeout 30 ssh -i "$W/$key" "${SSHO[@]}" "$@"; }
exit7() { ssh_as good "e2e@$VIP" 'exit 7'; [ $? -eq 7 ]; }
pty_refused() { ssh_as good -tt "e2e@$VIP" 'echo ok' >pty.out 2>&1; grep -qi 'pty allocation request failed' pty.out; }
sftp_put() {
  echo hello >"$W/up.txt"
  printf 'put %s %s\n' "$W/up.txt" "$W/down.txt" |
    timeout 30 sftp -i "$W/good" -o "ProxyCommand=nc -X 5 -x 127.0.0.1:$P_SOCKS_AGENT %h %p" \
      -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=yes \
      -o IdentitiesOnly=yes -P "$SSH_PORT" -b - "e2e@$VIP" >/dev/null 2>&1 &&
    grep -q hello "$W/down.txt"
}
OUT="$(ssh_as good "e2e@$VIP" 'echo ok' 2>ssh1.err)"
echo "ssh output: [$OUT]"
check "authorized key: ssh exec 'echo ok' prints ok" test "$OUT" = "ok"
check "authorized key: exit status propagates" exit7
check "unauthorized key is refused" not ssh_as bad "e2e@$VIP" 'echo ok'
check "pty request is refused" pty_refused
check "sftp works" sftp_put

say "whitelist: loopback canary on port $P_CANARY"
check "control node (no whitelist) EXPOSES the canary" socks_connect "$P_SOCKS_AGENT" "$CT_VIP" "$P_CANARY"
check "dawnnet does NOT expose the canary" not socks_connect "$P_SOCKS_AGENT" "$VIP" "$P_CANARY"
check "dawnnet does NOT expose its own socks5 port" not socks_connect "$P_SOCKS_AGENT" "$VIP" "$P_SOCKS_DAWNNET"
check "dawnnet exposes the ssh port" socks_connect "$P_SOCKS_AGENT" "$VIP" "$SSH_PORT"

say "outbound through dawnnet's socks5 still works"
python3 -I -m http.server "$P_AGENT_SVC" --bind 127.0.0.1 --directory "$W" >agentsvc.log 2>&1 &
PIDS+=($!)
sleep 1
A_NODE_VIP="$(vip_of "$P_RPC_AGENT" agent)"
[ -z "$A_NODE_VIP" ] && A_NODE_VIP="$(cli "$P_RPC_AGENT" -o json node | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["ipv4_addr"].split("/")[0])')"
check "baseline: control node socks5 reaches the agent service ($A_NODE_VIP:$P_AGENT_SVC)" \
  socks_connect "$P_SOCKS_CTRL" "$A_NODE_VIP" "$P_AGENT_SVC"
check "dawnnet socks5 reaches a service on the agent ($A_NODE_VIP:$P_AGENT_SVC)" \
  socks_connect "$P_SOCKS_DAWNNET" "$A_NODE_VIP" "$P_AGENT_SVC"

say "status / leave"
timeout 20 "$DAWNNET" status | tee status.out
check "status shows the virtual IP" grep -q "$VIP" status.out
WORK_BEFORE="$(find "$W/state" -maxdepth 1 -name 'run-*' | wc -l)"
timeout 30 "$DAWNNET" leave
check "status after leave says not running" not timeout 10 "$DAWNNET" status
sleep 2
check "dawnnet process exited" not kill -0 "$DAWNNET_PID"
check "no easytier-core of dawnnet left behind" not pgrep -f "[s]tate/run-"
check "work dir removed ($WORK_BEFORE before)" test "$(find "$W/state" -maxdepth 1 -name 'run-*' | wc -l)" -lt "$WORK_BEFORE"

say "second join without --remote, stopped with SIGINT (Ctrl-C)"
timeout 200 "$DAWNNET" join abcd-efgh --server "http://127.0.0.1:$P_JOIN" --name e2e-plain \
  --socks5 0 --bind-device=false >dawnnet2.out 2>dawnnet2.err &
DAWNNET2_PID=$!
PIDS+=("$DAWNNET2_PID")
for _ in $(seq 1 60); do grep -q "Press Ctrl-C" dawnnet2.out 2>/dev/null && break; sleep 1; done
VIP2="$(sed -n 's/^  virtual IP : *//p' dawnnet2.out)"
for _ in $(seq 1 20); do
  [ -n "$(vip_of "$P_RPC_AGENT" e2e-plain)" ] && break
  sleep 1
done
check "plain join got a virtual IP ($VIP2)" test -n "$VIP2"
check "plain join has no ssh and no socks5 line" bash -c "! grep -q -E '^  (ssh|socks5) ' dawnnet2.out"
check "plain join: canary not exposed" not socks_connect "$P_SOCKS_AGENT" "$VIP2" "$P_CANARY"
check "plain join: no tcp port reachable (ssh port of run 1)" not socks_connect "$P_SOCKS_AGENT" "$VIP2" "$SSH_PORT"
kill -INT "$(pgrep -P "$DAWNNET2_PID")"
wait "$DAWNNET2_PID"
code=$?
check "SIGINT: dawnnet exits 0 (got $code)" test "$code" -eq 0
check "SIGINT: no easytier-core of dawnnet left behind" not pgrep -f "[s]tate/run-"
check "SIGINT: work dir removed" test "$(find "$W/state" -maxdepth 1 -name 'run-*' | wc -l)" -eq 0
check "state dir is private (0700)" test "$(stat -c %a "$W/state")" = 700
check "SIGINT: status says not running" not timeout 10 "$DAWNNET" status

echo
if [ "$fail" -eq 0 ]; then echo "ALL PASSED"; else echo "SOME CHECKS FAILED (logs in $W)"; fi
exit "$fail"
