# dawnnet

Join a dawnop network with a short join code. One static binary, no install,
no administrator rights needed by default. It bundles
[EasyTier](https://github.com/EasyTier/EasyTier) v2.6.4 (LGPL-3.0, see
`THIRD_PARTY/`).

```
dawnnet join ABCD-EFGH                 # user space, SOCKS5 gateway on 127.0.0.1:1080
dawnnet join ABCD-EFGH --remote        # also let the administrator run commands here
dawnnet join ABCD-EFGH --tun           # virtual network card (root/administrator)
dawnnet status
dawnnet leave                          # or Ctrl-C in the join terminal
```

`join` trades the code (sent in the `X-Net-Token` header over HTTPS) for a
device credential at `POST /api/net/join`, starts EasyTier with it, prints the
virtual IP and keeps running. The network secret never reaches the device.

## Options

| Option | Meaning |
|--------|---------|
| `--name NAME` | device name shown to the administrator (default: host name) |
| `--server URL` | join service, default `https://dawnop.com` (plain http only for loopback) |
| `--socks5 PORT` | SOCKS5 gateway port, default 1080, `0` turns it off |
| `--socks5-listen IP` | gateway address, default `127.0.0.1` |
| `--tun` | create a TUN device instead (needs root/administrator; Windows also needs `wintun.dll`) |
| `--remote` | start the built-in SSH server for the administrator |
| `--ssh-port PORT` | local port of that server, default a free port |
| `--easytier-bin PATH` | use this `easytier-core` (with `easytier-cli` beside it) instead of the bundled one |
| `--state-dir DIR` | private directory for run state (default: user cache dir; also `DAWNNET_STATE_DIR`; `status`/`leave` accept it too) |
| `--bind-device=false` | do not bind sockets to the physical NIC (needed on WSL2 and some test setups) |

## What is exposed

Nothing, unless you ask. EasyTier in user-space mode forwards inbound
connections from the network to services on this machine, loopback services
included, so dawnnet always passes a TCP/UDP port whitelist: with `--remote`
only the SSH port is open, otherwise a port nothing listens on. The SOCKS5
gateway is configured through a small config file so it can bind `127.0.0.1`
(the `--socks5` flag of EasyTier would bind all interfaces). The credential is
handed to EasyTier through its environment, not the command line.

`--remote` runs a minimal SSH server on `127.0.0.1`: public-key auth only, with
the keys the server sent at join time; `exec` and `sftp` only (no PTY, no
shell, no port forwarding); a fresh host key on every start, fingerprint printed.
It runs with the rights of the user who started dawnnet.

From a machine in the network:

```
ssh -o ProxyCommand="ncat --proxy 127.0.0.1:1080 --proxy-type socks5 %h %p" \
    -p <ssh-port> <user>@<virtual-ip> <command>
```

Without `ncat`, OpenBSD netcat (`nc`) does the same:

```
ssh -o ProxyCommand="nc -X 5 -x 127.0.0.1:1080 %h %p" \
    -p <ssh-port> <user>@<virtual-ip> <command>
```

On Windows, the OpenSSH client that ships with the system has no SOCKS tool of its own, but Git for Windows includes `connect.exe`, which speaks SOCKS5 with `-S`:

```
ssh -o ProxyCommand="\"C:/Program Files/Git/mingw64/bin/connect.exe\" -S 127.0.0.1:1080 %h %p" -p <ssh-port> <user>@<virtual-ip> <command>
```

`dawnnet licenses` prints the licenses of dawnnet, the bundled EasyTier (LGPL-3.0) and the Go dependencies, so the binary alone carries its notices.

The run state (control secret, extracted binaries) lives in a directory that is created 0700 and, on every start, must be a real directory (no symlink), owned by the current user and closed to others, otherwise dawnnet refuses it. State files name their work directory only by a generated name and cleanup never deletes anything outside the state directory. On hosts without a user profile (WinPE) it falls back to a directory next to the executable, with the same checks, or pass `--state-dir`.

## Build

```
client/scripts/fetch-easytier.sh     # download + verify the pinned EasyTier, once
client/scripts/build.sh              # five platforms into client/dist/ + SHA256SUMS; version from client/VERSION
cd client && go vet ./... && go test ./...
client/e2e/run.sh <dawnnet binary> <dir with easytier-core and easytier-cli>
```

Windows: the official EasyTier Windows archive's `easytier-core.exe` statically imports Npcap's
`Packet.dll`, which we may not redistribute, and v2.6.4 calls into it unconditionally on Windows
(not only under the faketcp feature), so there is no build-time flag that removes it. Windows
builds of dawnnet therefore bundle no EasyTier; bring your own official `easytier-core.exe` (with
Npcap installed) and pass `--easytier-bin`.

`go build -tags noembed` produces a build without bundled binaries (then
`--easytier-bin` is required); `go test -tags noembed ./...` needs no download.

HTTPS uses the system roots plus built-in ISRG roots (`scripts/fetch-roots.sh`),
because WinPE and minimal images often have no usable certificate store.

## Notes

- EasyTier binds a loopback SOCKS5 address to the `lo` device. On WSL2 kernels
  where that refuses connections, use `--socks5-listen 0.0.0.0` (the e2e script
  does, via `E2E_SOCKS_LISTEN`).
- `leave` only stops the local process. The device credential stays valid until
  it expires or the administrator removes the device.
- License: MIT for dawnnet (`LICENSE`), see `THIRD_PARTY/` for the rest.
