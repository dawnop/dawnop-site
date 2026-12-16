#!/usr/bin/env bash
# Regenerates internal/tlsroots/roots.pem from the ISRG roots published by
# Let's Encrypt. Each root is checked against a pinned SHA-256 fingerprint
# before it is accepted, so a tampered download fails loudly.
#
# usage: client/scripts/fetch-roots.sh
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="$here/../internal/tlsroots/roots.pem"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# name|path under https://letsencrypt.org/certs/|sha256 fingerprint of the DER
roots=(
  "ISRG Root X1|isrgrootx1.pem|96:BC:EC:06:26:49:76:F3:74:60:77:9A:CF:28:C5:A7:CF:E8:A3:C0:AA:E1:1A:8F:FC:EE:05:C0:BD:DF:08:C6"
  "ISRG Root X2|isrg-root-x2.pem|69:72:9B:8E:15:A8:6E:FC:17:7A:57:AF:B7:17:1D:FC:64:AD:D2:8C:2F:CA:8C:F1:50:7E:34:45:3C:CB:14:70"
  "ISRG Root YE|gen-y/root-ye.pem|E1:4F:FC:AD:5B:00:25:73:10:06:CA:A4:3A:12:1A:22:D8:E9:70:0F:4F:B9:CF:85:2F:02:A7:08:AA:5D:56:66"
  "ISRG Root YR|gen-y/root-yr.pem|E5:7B:7E:6F:15:0C:41:91:02:E8:D5:C0:55:72:9F:F9:67:B9:D1:A8:29:BF:00:CE:C8:9C:A6:04:EB:F4:A8:6F"
)

: >"$tmp/roots.pem"
for entry in "${roots[@]}"; do
  IFS='|' read -r name path want <<<"$entry"
  curl -fsSL --retry 3 -o "$tmp/cert.pem" "https://letsencrypt.org/certs/$path"
  got="$(openssl x509 -in "$tmp/cert.pem" -noout -fingerprint -sha256 | cut -d= -f2)"
  if [ "$got" != "$want" ]; then
    echo "fingerprint mismatch for $name: got $got, want $want" >&2
    exit 1
  fi
  echo "# $name" >>"$tmp/roots.pem"
  openssl x509 -in "$tmp/cert.pem" >>"$tmp/roots.pem"
done
mv "$tmp/roots.pem" "$out"
echo "wrote $out"
