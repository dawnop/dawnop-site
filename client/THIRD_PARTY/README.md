# Third-party software

## Go modules

Every Go module linked into the binary, including tailscale.com and tailcat
(BSD-3-Clause, the `remote`/`connect` transport) with their transitive
dependencies (gVisor, wireguard-go, ...), and the Go standard library, has its
license text in [`go-modules.txt`](go-modules.txt), together with the exact
module versions. The file is generated, not hand-written:

    client/scripts/third_party.py generate

`client/scripts/third_party.py check` runs in CI and fails when go.mod needs a
module (or version) the file does not list, so a new dependency cannot ship
without its license.

## Certificates

`internal/tlsroots/roots.pem` holds the public ISRG root certificates
(Let's Encrypt), fetched and fingerprint-checked by `scripts/fetch-roots.sh`.
