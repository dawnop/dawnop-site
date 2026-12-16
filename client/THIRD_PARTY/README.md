# Third-party software

## EasyTier (bundled, unmodified)

dawnnet embeds the official, unmodified `easytier-core` and `easytier-cli`
binaries of EasyTier **v2.6.4** (and, on Windows, the `wintun.dll` and
`Packet.dll` shipped in the same release archive). dawnnet runs them as a
separate program; it does not link against them.

- Project: https://github.com/EasyTier/EasyTier
- Copyright: the EasyTier authors (see the project repository)
- License: GNU Lesser General Public License v3.0, full text in
  [`EasyTier-LGPL-3.0.txt`](EasyTier-LGPL-3.0.txt)
- Source code of the exact version bundled:
  https://github.com/EasyTier/EasyTier/tree/v2.6.4
  (archive: https://github.com/EasyTier/EasyTier/archive/refs/tags/v2.6.4.tar.gz)
- Binaries are downloaded from the official release
  https://github.com/EasyTier/EasyTier/releases/tag/v2.6.4 by
  `scripts/fetch-easytier.sh`, which checks pinned SHA-256 values.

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
