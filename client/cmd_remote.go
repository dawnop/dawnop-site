package main

// Remote control over the Tailcat transport: `remote` publishes a machine,
// `connect` reaches it. See README.md.

import (
	"bufio"
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"os/user"
	"strings"
	"syscall"
	"time"

	"github.com/tailscale/tailcat"
	"golang.org/x/crypto/ssh"
	"golang.org/x/term"

	"github.com/dawnop/dawnop-site/client/internal/netapi"
	"github.com/dawnop/dawnop-site/client/internal/sshd"
	"github.com/dawnop/dawnop-site/client/internal/tcnet"
	"github.com/dawnop/dawnop-site/client/internal/token"
)

const tailcatUsage = `
remote control:
  dawnnet remote CODE [--name NAME] [--server URL]
        let the administrator run commands and use sftp on this machine; the
        code publishes this machine for as long as the process runs
  dawnnet connect CODE [--name NAME] [--listen 127.0.0.1:2222] [--server URL]
        look the remote up by its code, forward a local port to its ssh
        server, then use plain ssh/sftp (--name picks one when several are up)
  dawnnet remote --authorized-keys FILE|URL [options]
        without a server: ssh keys from a file, prints an address
  dawnnet connect ADDRESS [--listen 127.0.0.1:2222]
        without a server: connect to a printed address

relay options (both commands):
  --derp HOST:PORT        use this one DERP relay (default: tailcat's public relays)
  --derp-cert-pin PIN     sha256-raw:<hex> certificate pin for a self-signed --derp relay
  --derp-stun-port N      STUN port of that relay (default 3478, -1 = none)
  --derpmap-url URL       fetch the DERP map from URL instead
  --verbose               also print tailscale's internal log (or set DAWNNET_DEBUG=1)

remote options:
  --allow KEY[,KEY...]    only these client node keys may connect (connect prints its key)
`

type tcFlags struct {
	derp    tcnet.DERP
	allow   string
	verbose bool
}

// statusEvery is how often the path is checked; statusRefresh how often the
// line is repeated unchanged so the round trip time stays current.
const (
	statusEvery   = 5 * time.Second
	statusRefresh = 60 * time.Second
)

// logger returns the tailscale-internals logger: silent unless --verbose or
// DAWNNET_DEBUG is set. It also silences the standard logger, which some
// tailscale packages write to directly.
func (t *tcFlags) logger(stderr io.Writer) func(string, ...any) {
	if t.verbose || os.Getenv("DAWNNET_DEBUG") != "" {
		return func(f string, a ...any) { fmt.Fprintf(stderr, "[tailcat] "+f+"\n", a...) }
	}
	log.SetOutput(io.Discard)
	return nil
}

func (t *tcFlags) register(fs *flag.FlagSet, withAllow bool) {
	fs.StringVar(&t.derp.HostPort, "derp", "", "")
	fs.StringVar(&t.derp.CertPin, "derp-cert-pin", "", "")
	fs.IntVar(&t.derp.STUNPort, "derp-stun-port", 0, "")
	fs.StringVar(&t.derp.MapURL, "derpmap-url", "", "")
	fs.BoolVar(&t.verbose, "verbose", false, "")
	if withAllow {
		fs.StringVar(&t.allow, "allow", "", "")
	}
}

// checkKeysURL validates an --authorized-keys URL. Plain http is only allowed
// for loopback hosts so SSH authorization material is never fetched in the
// clear over the network.
func checkKeysURL(raw string) (*url.URL, error) {
	u, err := url.Parse(raw)
	if err != nil || u.Host == "" {
		return nil, fmt.Errorf("invalid --authorized-keys URL %q", raw)
	}
	switch u.Scheme {
	case "https":
	case "http":
		ip := net.ParseIP(u.Hostname())
		if u.Hostname() != "localhost" && (ip == nil || !ip.IsLoopback()) {
			return nil, errors.New("--authorized-keys URL must use https (http is only allowed for loopback)")
		}
	default:
		return nil, fmt.Errorf("unsupported --authorized-keys URL scheme %q", u.Scheme)
	}
	return u, nil
}

// loadAuthorizedKeys reads authorized_keys text from a file or an https URL
// (plain http is allowed only for loopback).
func loadAuthorizedKeys(ctx context.Context, src string) ([]string, error) {
	var b []byte
	if strings.HasPrefix(src, "https://") || strings.HasPrefix(src, "http://") {
		if _, err := checkKeysURL(src); err != nil {
			return nil, err
		}
		ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
		defer cancel()
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, src, nil)
		if err != nil {
			return nil, err
		}
		resp, err := netapi.NewHTTPClient().Do(req)
		if err != nil {
			return nil, fmt.Errorf("fetch authorized keys: %w", err)
		}
		defer resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			return nil, fmt.Errorf("fetch authorized keys: %s", resp.Status)
		}
		if b, err = io.ReadAll(io.LimitReader(resp.Body, 64<<10)); err != nil {
			return nil, err
		}
	} else {
		var err error
		if b, err = os.ReadFile(src); err != nil {
			return nil, err
		}
	}
	return []string{string(b)}, nil
}

// splitArgs parses flags and at most one positional argument, in any order.
func splitArgs(fs *flag.FlagSet, args []string) (string, error) {
	var pos string
	rest := args
	for {
		if err := fs.Parse(rest); err != nil {
			return "", err
		}
		if fs.NArg() == 0 {
			return pos, nil
		}
		if pos != "" {
			return "", fmt.Errorf("unexpected argument %q", fs.Arg(0))
		}
		pos = fs.Arg(0)
		rest = fs.Args()[1:]
	}
}

// hint words a server refusal for the person at the keyboard.
func hint(err error) error {
	var ae *netapi.APIError
	if errors.As(err, &ae) {
		if h := ae.Hint(); h != "" {
			return fmt.Errorf("%s (%d): %s", h, ae.Status, ae.Detail)
		}
	}
	return err
}

func cmdRemote(args []string, stdout, stderr io.Writer) error {
	fs := flag.NewFlagSet("remote", flag.ContinueOnError)
	fs.SetOutput(stderr)
	var t tcFlags
	t.register(fs, true)
	keysSrc := fs.String("authorized-keys", "", "")
	server := fs.String("server", defaultServer, "")
	name := fs.String("name", "", "")
	arg, err := splitArgs(fs, args)
	if err != nil {
		return err
	}
	byCode := arg != ""
	if byCode && *keysSrc != "" {
		return errors.New("give either a code or --authorized-keys, not both")
	}
	if !byCode && *keysSrc == "" {
		return errors.New("usage: dawnnet remote CODE   (or --authorized-keys FILE|URL for a hand-passed address)")
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	var (
		lines   []string
		cfg     *netapi.RemoteConfig
		api     *netapi.Remote
		code    string
		derpSet = t.derp.HostPort != ""
	)
	if byCode {
		if code, err = token.Normalize(arg); err != nil {
			return err
		}
		if *name == "" {
			if *name, err = os.Hostname(); err != nil || *name == "" {
				*name = "remote"
			}
		}
		api = &netapi.Remote{HC: netapi.NewHTTPClient(), Server: *server, Code: code}
		if cfg, err = api.Config(ctx); err != nil {
			return hint(err)
		}
		lines = cfg.SSHAuthorizedKeys
		if !derpSet {
			t.derp = tcnet.DERP{HostPort: cfg.Relay.HostPort(), CertPin: cfg.Relay.CertPin, STUNPort: cfg.Relay.STUNPort}
		}
	} else if lines, err = loadAuthorizedKeys(ctx, *keysSrc); err != nil {
		return err
	}
	keys, err := sshd.ParseAuthorizedKeys(lines)
	if err != nil {
		return err
	}
	ssh, err := sshd.New(keys)
	if err != nil {
		return err
	}
	ssh.Logf = func(f string, a ...any) { fmt.Fprintf(stderr, "[ssh] "+f+"\n", a...) }

	var allow = splitList(t.allow)
	nk, err := tcnet.ParseNodeKeys(allow)
	if err != nil {
		return err
	}
	r, err := tcnet.Start(ctx, t.derp, nk, t.logger(stderr))
	if err != nil {
		return err
	}
	ssh.Attach(r.Listener)
	defer func() { ssh.Close(); _ = r.Close() }()

	if byCode {
		// What is about to be published must name the relay the site hands out,
		// or nobody (connect checks the same) would dial it.
		if err := tcnet.CheckAddrRelay(r.Addr, t.derp); err != nil {
			return fmt.Errorf("own address: %w", err)
		}
	}
	if !byCode {
		fmt.Fprintf(stdout, "address    : %s\n", r.Addr)
	}
	fmt.Fprintf(stdout, "host key   : %s (new on every start)\n", ssh.Fingerprint)
	fmt.Fprintf(stdout, "ssh        : exec and sftp only, no terminal; %d authorized key(s)\n", len(keys))
	if len(nk) > 0 {
		fmt.Fprintf(stdout, "allowed    : %d client node key(s)\n", len(nk))
	}

	done := make(chan error, 1)
	go func() { done <- ssh.Serve() }()

	// Publish only once the server is listening, so the address works the
	// moment someone looks it up.
	var reg *netapi.Registered
	if byCode {
		rctx, cancel := context.WithTimeout(ctx, 30*time.Second)
		reg, err = api.Register(rctx, *name, string(r.Addr), ssh.HostKey)
		cancel()
		if err != nil {
			return hint(err)
		}
		// Whatever happens next, leave the server a clean book.
		defer func() {
			cctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			_ = api.Close(cctx, reg.RemoteID)
		}()
		// The keys in the register answer are the ones in force at the moment of
		// publishing, so they win over the ones read at the start: an
		// administrator who changed them in between is honoured from the first
		// login on.
		regKeys, err := sshd.ParseAuthorizedKeys(reg.SSHAuthorizedKeys)
		if err != nil || len(regKeys) == 0 {
			return fmt.Errorf("the server's ssh keys at publish time are unusable: %v", err)
		}
		ssh.SetKeys(regKeys)
		keys = regKeys
		fmt.Fprintf(stdout, "published  : as %q under code %s\n", *name, displayCode(code))
		fmt.Fprintf(stdout, "\non the other machine:\n  dawnnet connect %s\n", displayCode(code))
	} else {
		fmt.Fprintf(stdout, "\non the other machine:\n  dawnnet connect %s\n", r.Addr)
	}
	fmt.Fprintf(stdout, "\nThe address stops working when this process exits. Press Ctrl-C to stop.\n")

	go tcnet.Watch(ctx, statusEvery, statusRefresh,
		func(context.Context) ([]tcnet.Path, error) { return r.Paths(), nil },
		func(line string) { fmt.Fprintf(stdout, "[path] %s\n", line) })

	ended := make(chan error, 1)
	if byCode {
		period := time.Duration(reg.HeartbeatS) * time.Second
		if period < time.Second {
			period = 20 * time.Second
		}
		go func() {
			ended <- api.KeepAlive(ctx, reg.RemoteID, period, func(err error) {
				fmt.Fprintf(stderr, "heartbeat failed, will retry: %v\n", err)
			})
		}()
	}
	select {
	case <-ctx.Done():
		fmt.Fprintln(stdout, "\nstopping ...")
		return nil
	case err := <-ended:
		if netapi.IsGone(err) {
			fmt.Fprintln(stdout, "\nthe server ended this session; stopping ...")
			return nil
		}
		return err
	case err := <-done:
		return err
	}
}

func displayCode(code string) string {
	if len(code) == token.Len {
		return code[:4] + "-" + code[4:]
	}
	return code
}

// newestPerName keeps one session per name, the one with the latest LastSeen,
// and says so on stderr when it drops a duplicate.
func newestPerName(in []netapi.Session, stderr io.Writer) []netapi.Session {
	var out []netapi.Session
	idx := map[string]int{}
	for _, s := range in {
		i, ok := idx[s.Name]
		if !ok {
			idx[s.Name] = len(out)
			out = append(out, s)
			continue
		}
		if s.LastSeen > out[i].LastSeen {
			out[i] = s
		}
		fmt.Fprintf(stderr, "several remotes are named %q; using the one seen most recently\n", s.Name)
	}
	return out
}

// pickSession chooses the remote to connect to among the live ones.
//
// A code holder can register a remote of their own, so the only live session
// is not trustworthy just because it is the only one: it is taken without a
// question only when --name was given and matches. Otherwise an interactive
// terminal gets the name and host key fingerprint and has to answer y, and a
// non-interactive run is refused.
func pickSession(items []netapi.Session, name string, in io.Reader, interactive bool, stdout, stderr io.Writer) (netapi.Session, error) {
	var match []netapi.Session
	for _, s := range items {
		if name == "" || s.Name == name {
			match = append(match, s)
		}
	}
	// Sessions sharing a name (a killed remote not yet timed out) collapse to
	// the one seen last.
	match = newestPerName(match, stderr)
	switch {
	case len(match) == 1 && name != "":
		return match[0], nil
	case len(match) == 1:
		if !interactive {
			return netapi.Session{}, fmt.Errorf("refusing to pick the only remote (%q) without --name: pass --name %s, or run in a terminal to confirm it", match[0].Name, match[0].Name)
		}
		fp := "none published"
		if pk, _, _, _, err := ssh.ParseAuthorizedKey([]byte(match[0].HostKey)); err == nil {
			fp = ssh.FingerprintSHA256(pk)
		}
		fmt.Fprintf(stdout, "remote     : %s\nhost key   : %s\n", match[0].Name, fp)
		fmt.Fprint(stdout, "Connect to this remote? Anyone holding the code can register one. [y/N] ")
		line, _ := bufio.NewReader(in).ReadString('\n')
		if a := strings.ToLower(strings.TrimSpace(line)); a != "y" && a != "yes" {
			return netapi.Session{}, errors.New("not confirmed")
		}
		return match[0], nil
	case len(match) == 0 && len(items) == 0:
		return netapi.Session{}, errors.New("no remote is online under this code (is `dawnnet remote` running on the other machine?)")
	case len(match) == 0:
		fmt.Fprintf(stderr, "no remote named %q; online:\n", name)
	default:
		fmt.Fprintln(stderr, "several remotes are online under this code; pick one with --name:")
	}
	for _, s := range items {
		fmt.Fprintf(stderr, "  %s\n", s.Name)
	}
	return netapi.Session{}, errors.New("choose a remote with --name")
}

func cmdConnect(args []string, stdout, stderr io.Writer) error {
	fs := flag.NewFlagSet("connect", flag.ContinueOnError)
	fs.SetOutput(stderr)
	var t tcFlags
	t.register(fs, false)
	listen := fs.String("listen", "127.0.0.1:2222", "")
	server := fs.String("server", defaultServer, "")
	name := fs.String("name", "", "")
	// The address or code may come before or after the flags.
	addr, err := splitArgs(fs, args)
	if err != nil {
		return err
	}
	if addr == "" {
		return errors.New("missing code or address: dawnnet connect <code>")
	}
	if host, _, err := net.SplitHostPort(*listen); err != nil {
		return fmt.Errorf("--listen: %w", err)
	} else if ip := net.ParseIP(host); ip == nil || !ip.IsLoopback() {
		fmt.Fprintf(stderr, "warning: listening on %s; anyone who can reach it can try to log in to the remote\n", *listen)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	// An 8-character code is looked up; anything longer is the address itself.
	var (
		api     *netapi.Remote
		relay   netapi.Relay
		hostKey string
	)
	if code, err := token.Normalize(addr); err == nil {
		api = &netapi.Remote{HC: netapi.NewHTTPClient(), Server: *server, Code: code}
		lctx, cancel := context.WithTimeout(ctx, 30*time.Second)
		items, r, err := api.Lookup(lctx)
		cancel()
		if err != nil {
			return hint(err)
		}
		relay = r
		s, err := pickSession(items, *name, os.Stdin, term.IsTerminal(int(os.Stdin.Fd())), stdout, stderr)
		if err != nil {
			return err
		}
		fmt.Fprintf(stdout, "remote     : %s\n", s.Name)
		addr = s.Address
		hostKey = s.HostKey
	} else if *name != "" {
		return errors.New("--name only applies when connecting by code")
	}
	if _, err := tailcat.ParseAddr(tailcat.Addr(addr)); err != nil {
		return fmt.Errorf("bad address: %w", err)
	}
	if api != nil {
		// A published address carries its own relay details and anyone with
		// the code can publish one: only dial it if it names this site's relay.
		d := t.derp
		if d.HostPort == "" {
			if relay.Host != "" && relay.Port != 0 {
				d = tcnet.DERP{HostPort: relay.HostPort(), CertPin: relay.CertPin, STUNPort: relay.STUNPort}
			} else {
				cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
				cfg, err := api.Config(cctx)
				cancel()
				if err != nil {
					return hint(err)
				}
				d = tcnet.DERP{HostPort: cfg.Relay.HostPort(), CertPin: cfg.Relay.CertPin, STUNPort: cfg.Relay.STUNPort}
			}
		}
		if err := tcnet.CheckAddrRelay(tailcat.Addr(addr), d); err != nil {
			return fmt.Errorf("refusing the published address: %w", err)
		}
	}

	// Bind first, so a busy port fails at once. Connections that arrive while
	// the tunnel comes up wait in the kernel's accept queue instead of being
	// refused, and "ready" is printed only after the remote has answered.
	ln, err := net.Listen("tcp", *listen)
	if err != nil {
		return err
	}
	defer ln.Close()
	c := tcnet.NewClient(tailcat.Addr(addr), t.derp, t.logger(stderr))
	fmt.Fprintf(stdout, "connecting ...\n")
	if _, err := c.Ping(ctx); err != nil {
		tcnet.BoundedClose(c)
		if ctx.Err() != nil {
			return nil
		}
		return fmt.Errorf("reach remote: %w", err)
	}
	u := "<user>"
	if cu, err := user.Current(); err == nil {
		u = cu.Username
		if i := strings.LastIndexByte(u, '\\'); i >= 0 {
			u = u[i+1:]
		}
	}
	lp := ln.Addr().(*net.TCPAddr)
	fmt.Fprintf(stdout, "node key   : %s (for the remote's --allow)\n", c.PublicKey())
	fmt.Fprintf(stdout, "forwarding : %s -> remote ssh\n", ln.Addr())
	hostOpts := "-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null"
	if hostKey != "" {
		// The remote published its ssh host key under the code: pin it, so ssh
		// refuses a different server behind the forwarded port.
		kh, err := writeKnownHosts(lp, hostKey)
		if err != nil {
			return err
		}
		defer os.Remove(kh)
		hostOpts = fmt.Sprintf("-o StrictHostKeyChecking=yes -o UserKnownHostsFile=%q", kh)
		if pk, _, _, _, err := ssh.ParseAuthorizedKey([]byte(hostKey)); err == nil {
			fmt.Fprintf(stdout, "host key   : %s (published by the remote, pinned below)\n", ssh.FingerprintSHA256(pk))
		}
	} else if api != nil {
		fmt.Fprintf(stderr, "warning: the remote published no ssh host key; the commands below do not check it\n")
	}
	fmt.Fprintf(stdout, "\n  ssh -p %d %s %s@%s <cmd>\n", lp.Port, hostOpts, u, lp.IP)
	fmt.Fprintf(stdout, "  sftp -P %d %s %s@%s\n", lp.Port, hostOpts, u, lp.IP)
	fmt.Fprintf(stdout, "\nready. Press Ctrl-C to stop.\n")
	go tcnet.Watch(ctx, statusEvery, statusRefresh,
		func(pctx context.Context) ([]tcnet.Path, error) {
			p, err := tcnet.ClientPath(pctx, c)
			if err != nil {
				return nil, err
			}
			return []tcnet.Path{p}, nil
		},
		func(line string) { fmt.Fprintf(stdout, "[path] %s\n", line) })
	return tcnet.Forward(ctx, c, ln, func(f string, a ...any) { fmt.Fprintf(stderr, "[tailcat] "+f+"\n", a...) })
}

func splitList(s string) []string {
	var out []string
	for _, p := range strings.Split(s, ",") {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}

// writeKnownHosts makes a one-entry known_hosts file for the forwarded port.
// The caller removes it.
func writeKnownHosts(lp *net.TCPAddr, hostKey string) (string, error) {
	f, err := os.CreateTemp("", "dawnnet-known-hosts-*")
	if err != nil {
		return "", err
	}
	defer f.Close()
	if _, err := fmt.Fprintf(f, "[%s]:%d %s\n", lp.IP, lp.Port, hostKey); err != nil {
		os.Remove(f.Name())
		return "", err
	}
	return f.Name(), nil
}
