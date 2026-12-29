// Package tcnet is the Tailcat transport of "dawnnet remote" and "dawnnet
// connect": remote control over the Tailcat transport.
//
// The remote side runs a tailcat.Server with an ephemeral identity and exposes
// a net.Listener on virtual port SSHPort; dawnnet's own sshd (internal/sshd)
// serves on it. The operator side dials that port through a tailcat.Client and
// relays it to a local TCP port, so plain ssh and sftp work unchanged.
//
// A tailcat address is a bearer secret for reaching the SSH handshake (it
// carries a pre-shared key); the SSH authorized keys are the real gate.
package tcnet

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/netip"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/tailscale/tailcat"
	"tailscale.com/tailcfg"
	"tailscale.com/types/key"
)

// SSHPort is the virtual TCP port inside the tailcat network.
const SSHPort = 22

const dialTimeout = 30 * time.Second

// DERP describes where relay traffic goes. Zero value: tailcat's built-in
// default map (public relays, not usable from mainland China).
type DERP struct {
	MapURL   string // fetch the DERP map from here
	HostPort string // or: one relay node, host:port (takes precedence)
	CertPin  string // "sha256-raw:<hex>" for a self-signed relay certificate
	STUNPort int    // 0 = 3478, -1 = none

	insecure bool // tests only: skip relay certificate checks
}

// Region builds the explicit relay region for HostPort, or nil if unset.
func (d DERP) Region() (*tailcfg.DERPRegion, error) {
	if d.HostPort == "" {
		if d.CertPin != "" {
			return nil, errors.New("--derp-cert-pin needs --derp HOST:PORT")
		}
		return nil, nil
	}
	host, ps, err := net.SplitHostPort(d.HostPort)
	if err != nil {
		return nil, fmt.Errorf("--derp: %w", err)
	}
	port, err := strconv.Atoi(ps)
	if err != nil || port < 1 || port > 65535 {
		return nil, fmt.Errorf("--derp: bad port %q", ps)
	}
	if d.CertPin != "" && !strings.HasPrefix(d.CertPin, "sha256-raw:") {
		return nil, errors.New("--derp-cert-pin must look like sha256-raw:<hex>")
	}
	n := &tailcfg.DERPNode{
		Name: "dawn1", RegionID: 900, HostName: host,
		CertName: d.CertPin, DERPPort: port, STUNPort: d.STUNPort,
		InsecureForTests: d.insecure,
	}
	if ip, err := netip.ParseAddr(host); err == nil {
		if ip.Is4() {
			n.IPv4, n.IPv6 = host, "none"
		} else {
			n.IPv4, n.IPv6 = "none", host
		}
	}
	return &tailcfg.DERPRegion{RegionID: 900, RegionCode: "dawn", RegionName: "dawnop", Nodes: []*tailcfg.DERPNode{n}}, nil
}

// ParseNodeKeys parses client node public keys ("nodekey:<hex>") for --allow.
func ParseNodeKeys(list []string) ([]key.NodePublic, error) {
	var out []key.NodePublic
	for _, s := range list {
		var k key.NodePublic
		if err := k.UnmarshalText([]byte(strings.TrimSpace(s))); err != nil {
			return nil, fmt.Errorf("bad node key %q: %w", s, err)
		}
		out = append(out, k)
	}
	return out, nil
}

// quiet turns a nil logger into a silent one; tailcat would otherwise fall
// back to log.Printf and print its engine chatter.
func quiet(logf func(string, ...any)) func(string, ...any) {
	if logf == nil {
		return func(string, ...any) {}
	}
	return logf
}

// Remote is a running tailcat server. Close ends it and invalidates Addr.
type Remote struct {
	Addr     tailcat.Addr
	Listener net.Listener
	srv      *tailcat.Server
}

// Start brings up an ephemeral tailcat server and listens on SSHPort. Every
// call makes new keys, so an address dies with the process. With a non-empty
// allow, only those client node keys may connect.
func Start(ctx context.Context, d DERP, allow []key.NodePublic, logf func(string, ...any)) (*Remote, error) {
	region, err := d.Region()
	if err != nil {
		return nil, err
	}
	s := &tailcat.Server{Region: region, DERPMapURL: d.MapURL}
	s.Logf = quiet(logf)
	var ks tailcat.KeySet
	if len(allow) > 0 {
		for _, k := range allow {
			ks.Add(k)
		}
		s.AllowClient = ks.Contains
	}
	ln, err := s.Listen(ctx, "tcp", ":"+strconv.Itoa(SSHPort))
	if err != nil {
		_ = s.Close()
		return nil, fmt.Errorf("start tailcat server: %w", err)
	}
	t0 := time.Now()
	if err := waitHomeRelay(ctx, s); err != nil {
		_ = ln.Close()
		BoundedClose(s)
		return nil, err
	}
	quiet(logf)("home relay chosen after %v", time.Since(t0).Round(time.Millisecond))
	if err := probeRelay(ctx, s, d, &ks, len(allow) > 0, logf); err != nil {
		_ = ln.Close()
		BoundedClose(s)
		return nil, err
	}
	return &Remote{Addr: s.TailcatAddr(), Listener: ln, srv: s}, nil
}

// homeRelayWait bounds how long Start waits for the server to pick its home
// relay.
const homeRelayWait = 30 * time.Second

// waitHomeRelay blocks until the server has chosen its home DERP relay. The
// relay drops packets sent to a key that is not connected yet, so an address
// published before this point can be dialled while the relay side is not
// reachable: the client's first handshake packets vanish and, on a loaded
// machine where choosing the relay (a STUN round) takes seconds, its 10 s ping
// can run out. Waiting here makes "address printed" mean "reachable".
func waitHomeRelay(ctx context.Context, s *tailcat.Server) error {
	tick := time.NewTicker(25 * time.Millisecond)
	defer tick.Stop()
	deadline := time.After(homeRelayWait)
	for {
		if st := s.Status(); st != nil && st.Self != nil && st.Self.Relay != "" {
			return nil
		}
		select {
		case <-tick.C:
		case <-ctx.Done():
			return ctx.Err()
		case <-deadline:
			return errors.New("no home relay chosen after " + homeRelayWait.String() + ": is the relay reachable?")
		}
	}
}

// probeWait bounds the self-probe; tailcat's own ping gives up after 10 s per
// try, so this is two tries.
var probeWait = 22 * time.Second

// probeRelay proves the relay is usable from this machine: a throwaway client
// pings the server through the relay, which only succeeds when both sides can
// open their TLS connection to it (certificate pin included) and the relay
// forwards between them. Choosing a home relay (waitHomeRelay) says nothing
// about that: it is decided by STUN, before any TLS handshake, so with a wrong
// pin or a closed relay port the server would still look healthy and publish an
// address nobody can reach. The probe client uses the address the server will
// publish, so it also exercises the relay details embedded in it.
func probeRelay(ctx context.Context, s *tailcat.Server, d DERP, ks *tailcat.KeySet, restricted bool, logf func(string, ...any)) error {
	c := NewClient(s.TailcatAddr(), d, logf)
	defer BoundedClose(c)
	// The probe must leave no trace: drop its peer entry so the status lines
	// that list connected clients only ever show real ones.
	defer s.DisconnectClient(c.PublicKey())
	if restricted {
		// The probe is this process's own client; without this an --allow list
		// would turn it away.
		ks.Add(c.PublicKey())
		defer ks.Remove(c.PublicKey())
	}
	pctx, cancel := context.WithTimeout(ctx, probeWait)
	defer cancel()
	t0 := time.Now()
	var err error
	for pctx.Err() == nil {
		if _, err = c.Ping(pctx); err == nil {
			quiet(logf)("relay probe answered after %v", time.Since(t0).Round(time.Millisecond))
			return nil
		}
	}
	if ctx.Err() != nil {
		return ctx.Err()
	}
	return fmt.Errorf("the relay does not carry traffic from this machine (%v): check --derp-cert-pin and that the relay port is reachable", err)
}

func normSTUNPort(port int) int {
	if port == 0 {
		return 3478
	}
	return port
}

// CheckAddrRelay refuses an address whose embedded relay is not the one in d:
// exactly one region with exactly one node, that node's host, port, IPv4/IPv6
// overrides, STUN port and certificate pin matching d's, and no switch that
// turns certificate checks off. An address carries its own relay details and
// whoever holds a code can publish any address, so a client that dials one must
// first make sure it would only talk to the site's relay.
func CheckAddrRelay(addr tailcat.Addr, d DERP) error {
	want, err := d.Region()
	if err != nil {
		return err
	}
	if want == nil {
		return errors.New("no relay to compare with")
	}
	ci, err := tailcat.ParseAddr(addr)
	if err != nil {
		return fmt.Errorf("bad address: %w", err)
	}
	if len(ci.Region) != 1 || len(ci.Region[0].Nodes) != 1 {
		return errors.New("the address does not name exactly one relay")
	}
	got, w := ci.Region[0].Nodes[0], want.Nodes[0]
	if got.InsecureForTests {
		return errors.New("the address asks to skip relay certificate checks")
	}
	if got.HostName != w.HostName || got.DERPPort != w.DERPPort || got.CertName != w.CertName {
		return fmt.Errorf("the address uses relay %s:%d, not this site's %s:%d", got.HostName, got.DERPPort, w.HostName, w.DERPPort)
	}
	if got.IPv4 != "" && got.IPv4 != w.IPv4 {
		return fmt.Errorf("the address overrides relay IPv4 with %q (expected %q)", got.IPv4, w.IPv4)
	}
	if got.IPv6 != "" && got.IPv6 != w.IPv6 {
		return fmt.Errorf("the address overrides relay IPv6 with %q (expected %q)", got.IPv6, w.IPv6)
	}
	if normSTUNPort(got.STUNPort) != normSTUNPort(w.STUNPort) {
		return fmt.Errorf("the address uses STUN port %d, not this site's %d", normSTUNPort(got.STUNPort), normSTUNPort(w.STUNPort))
	}
	return nil
}

// Close stops the server.
func (r *Remote) Close() error {
	_ = r.Listener.Close()
	BoundedClose(r.srv)
	return nil
}

// NewClient makes a tailcat client for addr with an ephemeral node key. The
// relay details normally travel inside addr; d.MapURL only matters for
// addresses that do not embed them. Its PublicKey is what a remote side's
// --allow list needs.
func NewClient(addr tailcat.Addr, d DERP, logf func(string, ...any)) *tailcat.Client {
	c := &tailcat.Client{Server: addr, DERPMapURL: d.MapURL}
	c.Logf = quiet(logf)
	return c
}

// Forward relays connections accepted on local to SSHPort of the tailcat
// server c talks to, until ctx ends. The client starts on the first
// connection and is shared by all of them; Forward closes it on return.
//
// When ctx ends every live relayed connection is closed (otherwise an open
// ssh session keeps its copy loops, and so Forward, alive forever), and the
// shutdown is bounded by closeGrace even if the tailcat client is slow to
// close.
func Forward(ctx context.Context, c *tailcat.Client, local net.Listener, logf func(string, ...any)) error {
	var (
		mu     sync.Mutex
		live   = map[net.Conn]struct{}{}
		closed bool
		wg     sync.WaitGroup
	)
	track := func(cs ...net.Conn) bool {
		mu.Lock()
		defer mu.Unlock()
		if closed {
			return false
		}
		for _, c := range cs {
			live[c] = struct{}{}
		}
		return true
	}
	untrack := func(cs ...net.Conn) {
		mu.Lock()
		defer mu.Unlock()
		for _, c := range cs {
			delete(live, c)
		}
	}
	shutdown := func() {
		mu.Lock()
		closed = true
		for c := range live {
			_ = c.Close()
		}
		mu.Unlock()
		_ = local.Close()
	}
	stop := make(chan struct{})
	defer close(stop)
	go func() {
		select {
		case <-ctx.Done():
			shutdown()
		case <-stop:
		}
	}()
	defer func() {
		shutdown()
		boundedWait(func() { wg.Wait(); _ = c.Close() }, closeGrace)
	}()
	for {
		lc, err := local.Accept()
		if err != nil {
			if ctx.Err() != nil {
				return nil
			}
			return err
		}
		if !track(lc) {
			_ = lc.Close()
			continue
		}
		wg.Add(1)
		go func() {
			defer wg.Done()
			defer untrack(lc)
			defer lc.Close()
			dctx, cancel := context.WithTimeout(ctx, dialTimeout)
			rc, err := c.DialTCPPort(dctx, SSHPort)
			cancel()
			if err != nil {
				if logf != nil && ctx.Err() == nil {
					logf("dial remote: %v", err)
				}
				return
			}
			if !track(rc) {
				_ = rc.Close()
				return
			}
			defer untrack(rc)
			defer rc.Close()
			pipe(lc, rc)
		}()
	}
}

// closeGrace bounds how long shutdown may wait for tailcat and for relayed
// connections; the address is dead once the process exits anyway.
const closeGrace = 3 * time.Second

// boundedWait runs f and returns when it finishes or after d, whichever is
// first. A stuck f is abandoned, not stopped.
func boundedWait(f func(), d time.Duration) {
	done := make(chan struct{})
	go func() { f(); close(done) }()
	select {
	case <-done:
	case <-time.After(d):
	}
}

// pipe copies both ways and returns when both directions have ended.
func pipe(a, b net.Conn) {
	var wg sync.WaitGroup
	cp := func(dst, src net.Conn) {
		defer wg.Done()
		_, _ = io.Copy(dst, src)
		if cw, ok := dst.(interface{ CloseWrite() error }); ok {
			_ = cw.CloseWrite()
		} else {
			_ = dst.Close()
		}
	}
	wg.Add(2)
	go cp(a, b)
	go cp(b, a)
	wg.Wait()
}
