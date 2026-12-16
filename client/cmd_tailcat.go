package main

// Prototype: remote control over the Tailcat transport instead of EasyTier.
// See README.md, "Tailcat prototype".

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"os/user"
	"strings"
	"syscall"
	"time"

	"github.com/tailscale/tailcat"

	"github.com/dawnop/dawnop-site/client/internal/sshd"
	"github.com/dawnop/dawnop-site/client/internal/tcnet"
)

const tailcatUsage = `
tailcat prototype (experimental, EasyTier is unaffected):
  dawnnet remote --authorized-keys FILE|URL [options]
        let holders of those ssh keys run commands and use sftp here; prints an
        address, valid only while this process runs
  dawnnet connect ADDRESS [--listen 127.0.0.1:2222]
        forward a local port to a remote's ssh server, then use plain ssh/sftp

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

// loadAuthorizedKeys reads authorized_keys text from a file or an http(s) URL.
func loadAuthorizedKeys(ctx context.Context, src string) ([]string, error) {
	var b []byte
	if strings.HasPrefix(src, "https://") || strings.HasPrefix(src, "http://") {
		ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
		defer cancel()
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, src, nil)
		if err != nil {
			return nil, err
		}
		resp, err := http.DefaultClient.Do(req)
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

func cmdRemote(args []string, stdout, stderr io.Writer) error {
	fs := flag.NewFlagSet("remote", flag.ContinueOnError)
	fs.SetOutput(stderr)
	var t tcFlags
	t.register(fs, true)
	keysSrc := fs.String("authorized-keys", "", "")
	if err := fs.Parse(args); err != nil {
		return err
	}
	if fs.NArg() != 0 {
		return fmt.Errorf("unexpected argument %q", fs.Arg(0))
	}
	if *keysSrc == "" {
		return errors.New("--authorized-keys FILE|URL is required")
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	lines, err := loadAuthorizedKeys(ctx, *keysSrc)
	if err != nil {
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

	fmt.Fprintf(stdout, "address    : %s\n", r.Addr)
	fmt.Fprintf(stdout, "host key   : %s (new on every start)\n", ssh.Fingerprint)
	fmt.Fprintf(stdout, "ssh        : exec and sftp only, no terminal; %d authorized key(s)\n", len(keys))
	if len(nk) > 0 {
		fmt.Fprintf(stdout, "allowed    : %d client node key(s)\n", len(nk))
	}
	fmt.Fprintf(stdout, "\non the other machine:\n  dawnnet connect %s\n", r.Addr)
	fmt.Fprintf(stdout, "\nThe address stops working when this process exits. Press Ctrl-C to stop.\n")

	go tcnet.Watch(ctx, statusEvery, statusRefresh,
		func(context.Context) ([]tcnet.Path, error) { return r.Paths(), nil },
		func(line string) { fmt.Fprintf(stdout, "[path] %s\n", line) })

	done := make(chan error, 1)
	go func() { done <- ssh.Serve() }()
	select {
	case <-ctx.Done():
		fmt.Fprintln(stdout, "\nstopping ...")
		return nil
	case err := <-done:
		return err
	}
}

func cmdConnect(args []string, stdout, stderr io.Writer) error {
	fs := flag.NewFlagSet("connect", flag.ContinueOnError)
	fs.SetOutput(stderr)
	var t tcFlags
	t.register(fs, false)
	listen := fs.String("listen", "127.0.0.1:2222", "")
	// The address may come before or after the flags.
	var addr string
	rest := args
	for {
		if err := fs.Parse(rest); err != nil {
			return err
		}
		if fs.NArg() == 0 {
			break
		}
		if addr != "" {
			return fmt.Errorf("unexpected argument %q", fs.Arg(0))
		}
		addr = fs.Arg(0)
		rest = fs.Args()[1:]
	}
	if addr == "" {
		return errors.New("missing address: dawnnet connect <address>")
	}
	if host, _, err := net.SplitHostPort(*listen); err != nil {
		return fmt.Errorf("--listen: %w", err)
	} else if ip := net.ParseIP(host); ip == nil || !ip.IsLoopback() {
		fmt.Fprintf(stderr, "warning: listening on %s; anyone who can reach it can try to log in to the remote\n", *listen)
	}
	if _, err := tailcat.ParseAddr(tailcat.Addr(addr)); err != nil {
		return fmt.Errorf("bad address: %w", err)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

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
	fmt.Fprintf(stdout, "\n  ssh -p %d -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null %s@%s <cmd>\n", lp.Port, u, lp.IP)
	fmt.Fprintf(stdout, "  sftp -P %d -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null %s@%s\n", lp.Port, u, lp.IP)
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
