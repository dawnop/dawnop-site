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

## Tailcat prototype (experimental)

An alternative transport for remote control, side by side with EasyTier (nothing
of EasyTier is removed or changed). It uses the
[tailcat](https://github.com/tailscale/tailcat) Go library (BSD-3, pinned to
v0.8.0, no API or wire stability promise upstream) only for the connection:
a `Server.Listen` listener on one side, `Client.DialTCPPort` on the other.
SSH is dawnnet's own server (`internal/sshd`: exec and sftp only, only the
given public keys), not tailcat's built-in one, which needs PowerShell on
Windows.

```
# on the machine to be controlled (no account, no install, no administrator):
# an administrator issued a join code at /admin/net
dawnnet remote ABCD-EFGH [--name pe-box] [--server https://dawnop.com]
#   published  : as "pe-box" under code ABCD-EFGH

# on the operator's machine
dawnnet connect ABCD-EFGH [--name pe-box] --listen 127.0.0.1:2222
ssh -p 2222 user@127.0.0.1 <cmd>
sftp -P 2222 user@127.0.0.1
```

With a code the server supplies everything: the ssh keys to trust (the admin's
`net_authorized_keys` setting) and the relay (`TAILCAT_DERP_*` on the server).
`remote` fetches that, starts the transport, publishes its address under the
code (`POST /api/net/remote/register`, which spends one use), then sends a
heartbeat every 20 s. `connect` looks the address up
(`GET /api/net/remote/lookup`, spends nothing); with several remotes online it
lists their names and wants `--name` (see below: even a single one needs it). When the session ends (administrator's
force close in `/admin/net`, code revoked, session expired) the next heartbeat
gets a 410 and `remote` exits; Ctrl-C or SIGTERM deregisters it first. Like
`join`, the base URL must be https (http only for loopback), a redirect is
refused, and the built-in root certificates are used. The address itself is
never printed in code mode.

Without a server, the same two commands work by hand:

```
dawnnet remote --authorized-keys keys.pub --derp relay.example:8443 --derp-cert-pin sha256-raw:...
#   address    : tc...            (valid only while this process runs)
dawnnet connect tc...  --listen 127.0.0.1:2222
```

- `--authorized-keys` is a file or an http(s) URL with authorized_keys lines.
- Relay: `--derp HOST:PORT` (one relay, with `--derp-cert-pin` for a self-signed
  certificate), or `--derpmap-url URL`. Without either, tailcat's public relays
  are used, which are slow from mainland China; run your own derper
  (`tailscale.com/cmd/derper` at the version in `go.mod`). The relay details are
  embedded in the address, so `connect` needs no relay flags.
- `--allow KEY,...` limits which client node keys may connect; `connect` prints
  its own node key (new on every run).
- Keys are ephemeral: the address (which carries a pre-shared key) dies with the
  `remote` process. The address is not the login: ssh still needs an authorized
  key, so a leaked address exposes only the SSH handshake. There is no
  per-device revocation; stop the process.
- `remote` publishes only after the relay has proved usable: it waits for the
  server to pick its home relay (the relay drops packets for a key that is not
  connected yet), then pings itself through the relay with a throwaway client.
  That ping needs the TLS handshake (the certificate pin included) and the
  relay's forwarding to work on both ends, which choosing a home relay does
  not (it is decided by STUN beforehand). A wrong pin or an unreachable relay
  port ends `remote` with "check --derp-cert-pin and that the relay port is
  reachable" before anything is registered, so no use of the code is spent.
- Test: `go test ./internal/tcnet/ ./internal/joinapi/` (in-process relay, fake
  server), `client/e2e/tailcat.sh` (real derper on 127.0.0.1, ssh exec, 10 MiB
  sftp, stranger key, address dies) and `client/e2e/remote-r1.sh` (the real
  backend jar too: codes, heartbeats, force close; needs `JAR` or a built
  `backend-dawn/backend-dawn.jar`, and java 21).
- Output: only dawnnet's own lines by default. Both sides print a `[path] ...`
  line every few seconds when the route changes (and once a minute otherwise):
  `direct IP:PORT` or `via DERP <region>`, and on `connect` the round trip time
  (from a disco ping; the remote side has no ping API, so no rtt there).
  `--verbose` or `DAWNNET_DEBUG=1` adds tailscale's internal log.
- `connect` binds the local port first (a busy port fails at once), prints
  `ready` only after the remote has answered, and connections made before that
  wait in the accept queue rather than being refused.
- Shutdown (Ctrl-C or SIGTERM) is bounded to about 3 seconds even with live ssh
  sessions; commands run by `remote` are killed as a process group on unix.
- Windows: `remote` and `connect` do not use EasyTier and work in the Windows
  build (`dawnnet-windows-amd64.exe`, also in WinPE). `join` and the other
  EasyTier commands need `--easytier-bin`, and say so when it is missing.
- Not done yet: relay admission control.

### Trust model in code mode

- **`connect` never picks a remote silently.** Whoever holds the code can
  register a remote of their own, so if the code leaks, an attacker can publish
  a fake one that the operator's `connect` would otherwise take for the real
  machine. `connect CODE` therefore proceeds only when `--name` was given and
  matches a live session; or, on an interactive terminal without `--name`,
  after it printed the remote's name and host key fingerprint and you typed
  `y`; with stdin not a terminal and no `--name` it exits with an error. Check
  the fingerprint against the one `dawnnet remote` printed on the controlled
  machine. Several remotes without `--name` list their names, as before.
  Sessions sharing a name collapse to the one seen most recently, and
  registering the same name again under a code replaces the previous session.
  If the path is still relayed 10 s after connecting, `connect` prints a
  one-time hint on stderr.

- **Who is who.** The administrator's ssh keys (setting `net_authorized_keys`)
  decide who may log in. The holder of a join code is the controlled machine's
  user and chooses what to publish under it, so everything a session carries
  (name, address, host key) is the holder's claim, not the server's.
- **ssh keys.** `remote` reads the keys from `config`, but the keys in the
  `register` answer are the ones in force at the moment of publishing and win:
  the ssh server is switched to them as soon as `register` returns.
- **Relay.** An address embeds its own relay details. `remote` checks its own
  address against the site's relay before publishing, and `connect` refuses any
  looked-up address whose relay (host, port, certificate pin) is not the one
  `config` names, or that asks to skip certificate checks, so a code holder
  cannot point the operator's machine at a relay of their choosing. The backend
  does not check this: the address is an opaque CBOR blob and parsing it is the
  client library's job.
- **Host key.** `remote` generates a new ssh host key on every start and
  publishes it (`host_key`, an `ssh-ed25519` line) with the address. `lookup`
  returns it, `connect` prints its fingerprint and writes a temporary
  known_hosts file for the forwarded port, and the ssh and sftp commands it
  prints use `StrictHostKeyChecking=yes` with that file. This stops anything
  other than the process that registered from answering on the forwarded port
  (the address's pre-shared key and relay already authenticate the path; this
  ties the ssh layer to the same process). It does not protect against the code
  holder themselves, who is the controlled machine and decides what it serves:
  treat files copied from a remote like any file from that machine. Without a
  published host key `connect` warns and prints the old unchecked commands.

## Build

```
client/scripts/fetch-easytier.sh     # download + verify the pinned EasyTier, once
client/scripts/build.sh              # five platforms into client/dist/ + SHA256SUMS; version from client/VERSION
cd client && go vet ./... && go test ./...
client/e2e/tailcat.sh                # Tailcat prototype, needs ssh, openssl and a Go toolchain
client/e2e/run.sh <dawnnet binary> <dir with easytier-core and easytier-cli>
```

Windows (the exe is built on every CI run, `windows/amd64`, pure Go): the official EasyTier Windows archive's `easytier-core.exe` statically imports Npcap's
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
