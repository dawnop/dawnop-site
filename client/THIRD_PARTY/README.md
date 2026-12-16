# Third-party software

## EasyTier (bundled, unmodified)

dawnnet embeds `easytier-core` and `easytier-cli` of EasyTier **v2.6.4**,
unmodified, and runs them as a separate program; it does not link against them.

- Project: https://github.com/EasyTier/EasyTier
- Copyright: the EasyTier authors (see the project repository)
- License: GNU Lesser General Public License v3.0, full text in
  [`EasyTier-LGPL-3.0.txt`](EasyTier-LGPL-3.0.txt)
- Source code of the exact version bundled:
  https://github.com/EasyTier/EasyTier/tree/v2.6.4
  (commit 8428a89d2dabc94c97d370ec607c6ca142473626,
  archive: https://github.com/EasyTier/EasyTier/archive/refs/tags/v2.6.4.tar.gz)

Where the binaries come from, per platform (`scripts/fetch-easytier.sh` checks
pinned SHA-256 values):

- Linux and macOS: the official release archives
  https://github.com/EasyTier/EasyTier/releases/tag/v2.6.4.
- Windows: **not bundled.** The official Windows archive's `easytier-core.exe`
  statically imports `Packet.dll` from Npcap (Nmap Software LLC), and the Npcap
  license does not allow redistribution without the Nmap Project's written
  consent (see https://github.com/nmap/npcap/blob/master/LICENSE). Removing
  the `faketcp` cargo feature does not help: v2.6.4 calls
  `pnet::datalink::interfaces()` unconditionally on Windows
  (`easytier/src/common/network.rs`), not only under that feature, so there is
  no build-time flag that drops the import. Until a real fix exists (an
  upstream patch, or a later EasyTier version that isolates this call),
  Windows builds of dawnnet bundle no EasyTier at all. Bring your own official
  `easytier-core.exe` (requires installing Npcap yourself) and pass
  `--easytier-bin`.
  - `wintun.dll` (WireGuard LLC) **is** bundled on Windows, taken unmodified
    from the official EasyTier archive; it is loaded only for `--tun`.
    License: full text in [`wintun-LICENSE.txt`](wintun-LICENSE.txt), whose
    § 3(d) permits redistribution bundled with software that only calls its
    API, which dawnnet does. Its sha256
    (`e5da8447dc2c320edc0fc52fa01885c103de8c118481f683643cacc3220dafce`)
    matches both the official EasyTier Windows archive's copy and the
    standalone `wintun-0.14.1.zip` published at https://www.wintun.net/
    (`bin/amd64/wintun.dll`, verified by hand when this file was written).

Replacing the bundled EasyTier: pass `--easytier-bin PATH` to `dawnnet join`
to use any compatible `easytier-core` (with `easytier-cli` next to it) instead
of the embedded copy.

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
