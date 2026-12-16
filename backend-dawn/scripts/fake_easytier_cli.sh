#!/bin/sh
# A stand-in for `easytier-cli`, for the white-box tests and the contract
# harness. It understands only the two calls the backend makes:
#
#   fake_easytier_cli.sh -p <rpc> credential generate --credential-id <id> --ttl <s> --allow-relay
#   fake_easytier_cli.sh -p <rpc> credential revoke <id>
#
# and answers in the real CLI's output format (v2.6.4). Every call appends its
# arguments to "$0.log". The behaviour is the first of:
#   0. mode "slow": a generate that sleeps 4 s, then behaves as "ok" (a node that
#      is slow to answer); mode "revokefail": generate works, revoke exits 1.
#   1. the contents of the file "$0.mode", when it exists (the contract harness
#      flips this between requests);
#   2. a prefix of the credential id: fail-*, junk-*, mismatch-*, badsecret-*,
#      notfound-*, hang-* (white-box tests choose the id, so they need no state);
#   3. "ok".
self="$0"
echo "$*" >> "$self.log"
[ "$3" = "credential" ] || { echo "unsupported" >&2; exit 2; }
action="$4"
id=""
if [ "$action" = "generate" ]; then
  shift 4
  while [ $# -gt 0 ]; do
    if [ "$1" = "--credential-id" ]; then id="$2"; fi
    shift
  done
else
  id="$5"
fi
mode=ok
case "$id" in
  fail-*) mode=fail ;;
  junk-*) mode=junk ;;
  mismatch-*) mode=mismatch ;;
  badsecret-*) mode=badsecret ;;
  notfound-*) mode=notfound ;;
esac
if [ -f "$self.mode" ]; then read -r mode < "$self.mode"; fi
[ "$mode" = slow ] && { sleep 4; mode=ok; }
[ "$mode" = revokefail ] && { if [ "$action" = generate ]; then mode=ok; else mode=fail; fi; }
case "$mode" in
  fail) echo "Error: failed to get manage client" >&2; exit 1 ;;
  junk) echo "hello"; exit 0 ;;
esac
if [ "$action" = "generate" ]; then
  case "$mode" in
    mismatch) id="other-$id" ;;
  esac
  secret="FAKESECRET${id}0000000000000000000000="
  [ "$mode" = "badsecret" ] && secret="not base64 at all"
  echo "Credential generated successfully:"
  echo "  credential_id:     $id"
  echo "  credential_secret: $secret"
  echo ""
  echo "To use this credential on a new node:"
  echo "  easytier-core --network-name <name> --secure-mode --credential $secret -p <node-url>"
else
  if [ "$mode" = "notfound" ]; then echo "Credential not found"; else echo "Credential revoked successfully"; fi
fi
