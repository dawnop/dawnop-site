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
- Windows: **built by this repository's workflow from the upstream v2.6.4 source
  with the faketcp feature disabled, and not containing Npcap.** The official
  Windows archive cannot be used: its `easytier-core.exe` imports `Packet.dll`
  from Npcap (Nmap Software LLC) statically, and the Npcap license does not allow
  redistribution without the Nmap Project's written consent. The faketcp feature
  is the only reason for that import, and dawnnet never uses faketcp.
  - Workflow: `.github/workflows/easytier-windows.yml`; inputs (upstream commit,
    Rust version, exact feature list): `client/easytier-win.pin`.
  - The source is unmodified; only cargo features differ from upstream's default
    build. The workflow fails if either built executable still imports
    `packet.dll` or `wpcap.dll`, after first checking that the same check flags
    the official executable.
  - The result is published as a release of this repository and its SHA-256 is
    pinned in `scripts/fetch-easytier.sh`.
  - `wintun.dll` (WireGuard LLC, https://www.wintun.net/) is taken unmodified
    from the official archive; it is loaded only for `--tun` and its license
    permits redistribution with an application.
  - Until the Windows build is pinned, Windows builds of dawnnet bundle no
    EasyTier and need `--easytier-bin`.

Replacing the bundled EasyTier: pass `--easytier-bin PATH` to `dawnnet join`
to use any compatible `easytier-core` (with `easytier-cli` next to it) instead
of the embedded copy. The wintun driver (`wintun.dll`) is distributed by
WireGuard LLC under its own terms, see https://www.wintun.net/.

## Go modules

| Module | License | File |
|--------|---------|------|
| golang.org/x/crypto | BSD-3-Clause | [`golang-x-crypto-LICENSE.txt`](golang-x-crypto-LICENSE.txt) |
| golang.org/x/sys | BSD-3-Clause | [`golang-x-sys-LICENSE.txt`](golang-x-sys-LICENSE.txt) |
| github.com/pkg/sftp | BSD-2-Clause | [`pkg-sftp-LICENSE.txt`](pkg-sftp-LICENSE.txt) |
| github.com/kr/fs | BSD-3-Clause | [`kr-fs-LICENSE.txt`](kr-fs-LICENSE.txt) |

## Certificates

`internal/tlsroots/roots.pem` holds the public ISRG root certificates
(Let's Encrypt), fetched and fingerprint-checked by `scripts/fetch-roots.sh`.
