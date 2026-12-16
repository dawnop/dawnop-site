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

### Windows: Packet.dll (Npcap) and wintun.dll

Two extra DLLs sit in the official Windows archive and are bundled next to
`easytier-core.exe`:

- `Packet.dll` is the Packet API library of **Npcap** (Nmap Project,
  Copyright (c) 2023 Insecure.Com LLC; file metadata says "The Packet API for
  Windows"). `easytier-core.exe` imports it statically (checked in its PE import
  table), so the program does not start without it, with or without `--tun`.
  EasyTier ships it in its own release archive; dawnnet copies it from there
  unchanged. Npcap is not free software: its license restricts redistribution
  (see https://npcap.com/oem/ and https://npcap.com/#download). Whoever
  publishes the Windows build of dawnnet must satisfy that license themselves,
  or leave Windows builds out and let users install Npcap and use
  `--easytier-bin`. This is an open licensing question, not a settled one.
- `wintun.dll` (WireGuard LLC, https://www.wintun.net/) is only loaded for
  `--tun`; the Wintun license permits redistribution of the unmodified DLL
  with an application.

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
