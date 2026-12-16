package main

// Prototype: remote control over the Tailcat transport instead of EasyTier.
// See README.md, "Tailcat prototype".

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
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

remote options:
  --allow KEY[,KEY...]    only these client node keys may connect (connect prints its key)
`

type tcFlags struct {
	derp  tcnet.DERP
	allow string
}

func (t *tcFlags) register(fs *flag.FlagSet, withAllow bool) {
	fs.StringVar(&t.derp.HostPort, "derp", "", "")
	fs.StringVar(&t.derp.CertPin, "derp-cert-pin", "", "")
	fs.IntVar(&t.derp.STUNPort, "derp-stun-port", 0, "")
	fs.StringVar(&t.derp.MapURL, "derpmap-url", "", "")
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
	r, err := tcnet.Start(ctx, t.derp, nk, nil)
	if err != nil {
		return err
	}
	ssh.Attach(r.Listener)
	// Closing a tailcat server with live sessions can take long; the address is
	// dead once the process exits anyway, so bound the wait.
	defer func() {
		closed := make(chan struct{})
		go func() { ssh.Close(); _ = r.Close(); close(closed) }()
		select {
		case <-closed:
		case <-time.After(3 * time.Second):
		}
	}()

	fmt.Fprintf(stdout, "address    : %s\n", r.Addr)
	fmt.Fprintf(stdout, "host key   : %s (new on every start)\n", ssh.Fingerprint)
	fmt.Fprintf(stdout, "ssh        : exec and sftp only, no terminal; %d authorized key(s)\n", len(keys))
	if len(nk) > 0 {
		fmt.Fprintf(stdout, "allowed    : %d client node key(s)\n", len(nk))
	}
	fmt.Fprintf(stdout, "\non the other machine:\n  dawnnet connect %s\n", r.Addr)
	fmt.Fprintf(stdout, "\nThe address stops working when this process exits. Press Ctrl-C to stop.\n")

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

	ln, err := net.Listen("tcp", *listen)
	if err != nil {
		return err
	}
	logf := func(f string, a ...any) { fmt.Fprintf(stderr, "[tailcat] "+f+"\n", a...) }
	c := tcnet.NewClient(tailcat.Addr(addr), t.derp, nil)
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
	fmt.Fprintf(stdout, "\nPress Ctrl-C to stop.\n")
	return tcnet.Forward(ctx, c, ln, logf)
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
