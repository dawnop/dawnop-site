# dawnnet

Remote control of a machine by a short code. One static binary, no install, no
administrator rights needed.

```
dawnnet remote ABCD-EFGH               # on the machine to be controlled
dawnnet connect ABCD-EFGH              # on the operator's machine
dawnnet licenses                       # licenses of dawnnet and its dependencies
```

## Remote control

dawnnet uses the [tailcat](https://github.com/tailscale/tailcat) Go library (BSD-3, pinned to
v0.8.0, no API or wire stability promise upstream) only for the connection:
a `Server.Listen` listener on one side, `Client.DialTCPPort` on the other.
SSH is dawnnet's own server (`internal/sshd`: exec and sftp only, only the
given public keys), not tailcat's built-in one, which needs PowerShell on
Windows.

```
# on the machine to be controlled (no account, no install, no administrator):
# an administrator issued a code at /admin/net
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
gets a 410 and `remote` exits; Ctrl-C or SIGTERM deregisters it first. The base URL must be https (http only for loopback), a redirect is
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
- Test: `go test ./internal/tcnet/ ./internal/netapi/` (in-process relay, fake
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
- Windows: `remote` and `connect` work in the Windows build
  (`dawnnet-windows-amd64.exe`, a pure Go build like the others).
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
  decide who may log in. The holder of a code is the controlled machine's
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
client/scripts/build.sh              # five platforms into client/dist/ + SHA256SUMS; version from client/VERSION
cd client && go vet ./... && go test ./...
client/e2e/tailcat.sh                # remote/connect over a real derper, needs ssh, openssl and a Go toolchain
client/e2e/remote-r1.sh              # the same with the real backend jar
```

All five targets (linux, darwin, windows) are plain `CGO_ENABLED=0` builds of
the same sources.

HTTPS uses the system roots plus built-in ISRG roots (`scripts/fetch-roots.sh`),
because WinPE and minimal images often have no usable certificate store.

License: MIT for dawnnet (`LICENSE`), see `THIRD_PARTY/` for the rest.
