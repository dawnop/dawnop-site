package tcnet

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"net"
	"net/http/httptest"
	"os"
	"strconv"
	"testing"
	"time"

	"github.com/pkg/sftp"
	"github.com/tailscale/tailcat"
	"golang.org/x/crypto/ssh"
	"tailscale.com/derp/derpserver"
	"tailscale.com/tailcfg"
	"tailscale.com/types/key"

	"github.com/dawnop/dawnop-site/client/internal/sshd"
)

func TestMain(m *testing.M) {
	// Keeps tailscale's engine from probing the real network in tests.
	os.Setenv("IN_TS_TEST", "true")
	os.Exit(m.Run())
}

// localDERP starts an in-process relay on 127.0.0.1 and returns a DERP value
// pointing at it.
func localDERP(t *testing.T) DERP {
	t.Helper()
	d := derpserver.New(key.NewNode(), t.Logf)
	t.Cleanup(func() { d.Close() })
	srv := httptest.NewUnstartedServer(derpserver.Handler(d))
	srv.StartTLS()
	t.Cleanup(srv.Close)
	return DERP{
		HostPort: "127.0.0.1:" + strconv.Itoa(srv.Listener.Addr().(*net.TCPAddr).Port),
		STUNPort: -1,
		insecure: true,
	}
}

func signer(t *testing.T) ssh.Signer {
	t.Helper()
	_, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	s, err := ssh.NewSignerFromKey(priv)
	if err != nil {
		t.Fatal(err)
	}
	return s
}

// startRemote runs the remote side the way cmdRemote wires it.
func startRemote(t *testing.T, d DERP, allow []key.NodePublic, authorized ssh.PublicKey) *Remote {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	r, err := Start(ctx, d, allow, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { r.Close() })
	s, err := sshd.New([]ssh.PublicKey{authorized})
	if err != nil {
		t.Fatal(err)
	}
	s.Logf = func(string, ...any) {}
	s.Attach(r.Listener)
	go func() { _ = s.Serve() }()
	t.Cleanup(s.Close)
	return r
}

// startForward runs the operator side and returns the local address.
func startForward(t *testing.T, r *Remote, d DERP) (string, context.CancelFunc) {
	t.Helper()
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { defer close(done); _ = Forward(ctx, NewClient(r.Addr, d, nil), ln, nil) }()
	t.Cleanup(func() { cancel(); <-done })
	return ln.Addr().String(), cancel
}

func dialSSH(addr string, s ssh.Signer) (*ssh.Client, error) {
	return ssh.Dial("tcp", addr, &ssh.ClientConfig{
		User:            "u",
		Auth:            []ssh.AuthMethod{ssh.PublicKeys(s)},
		HostKeyCallback: ssh.InsecureIgnoreHostKey(),
		Timeout:         40 * time.Second,
	})
}

func TestSSHAndSFTPOverTailcat(t *testing.T) {
	d := localDERP(t)
	good, stranger := signer(t), signer(t)
	r := startRemote(t, d, nil, good.PublicKey())
	addr, _ := startForward(t, r, d)

	c, err := dialSSH(addr, good)
	if err != nil {
		t.Fatalf("authorized key: %v", err)
	}
	defer c.Close()
	sess, err := c.NewSession()
	if err != nil {
		t.Fatal(err)
	}
	out, err := sess.Output("echo hello")
	sess.Close()
	if err != nil || string(bytes.TrimSpace(out)) != "hello" {
		t.Fatalf("exec: %q %v", out, err)
	}

	// sftp: 3 MiB round trip, checksummed.
	sc, err := sftp.NewClient(c)
	if err != nil {
		t.Fatal(err)
	}
	defer sc.Close()
	blob := make([]byte, 3<<20)
	_, _ = rand.Read(blob)
	path := t.TempDir() + "/blob"
	w, err := sc.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := w.Write(blob); err != nil {
		t.Fatal(err)
	}
	w.Close()
	rd, err := sc.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	var back bytes.Buffer
	if _, err := back.ReadFrom(rd); err != nil {
		t.Fatal(err)
	}
	rd.Close()
	if sha256.Sum256(back.Bytes()) != sha256.Sum256(blob) {
		t.Fatal("sftp round trip differs")
	}

	// A key the server was not given is refused at the ssh layer, even though
	// the tailcat address was valid.
	if c2, err := dialSSH(addr, stranger); err == nil {
		c2.Close()
		t.Fatal("stranger key was accepted")
	}
}

func TestAllowListRejectsOtherClients(t *testing.T) {
	d := localDERP(t)
	good := signer(t)
	// Allow some other node key: our client must not get through.
	other := key.NewNode().Public()
	r := startRemote(t, d, []key.NodePublic{other}, good.PublicKey())
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { defer close(done); _ = Forward(ctx, NewClient(r.Addr, d, nil), ln, nil) }()
	defer func() { cancel(); <-done }()
	c := &net.Dialer{Timeout: 5 * time.Second}
	// The forwarder accepts locally but the dial through tailcat times out, so
	// the ssh handshake never completes.
	conn, err := c.Dial("tcp", ln.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(8 * time.Second))
	if sc, _, _, err := ssh.NewClientConn(conn, "x", &ssh.ClientConfig{
		User: "u", Auth: []ssh.AuthMethod{ssh.PublicKeys(good)},
		HostKeyCallback: ssh.InsecureIgnoreHostKey(),
	}); err == nil {
		sc.Close()
		t.Fatal("client outside --allow got through")
	}
}

func TestRegionValidation(t *testing.T) {
	for _, d := range []DERP{
		{CertPin: "sha256-raw:ab"},
		{HostPort: "nohostport"},
		{HostPort: "h:0"},
		{HostPort: "h:1", CertPin: "md5:x"},
	} {
		if _, err := d.Region(); err == nil {
			t.Errorf("%+v: want error", d)
		}
	}
	r, err := DERP{HostPort: "10.0.0.1:8443", CertPin: "sha256-raw:ab"}.Region()
	if err != nil || r.Nodes[0].DERPPort != 8443 || r.Nodes[0].CertName != "sha256-raw:ab" || r.Nodes[0].IPv4 != "10.0.0.1" {
		t.Fatalf("region: %+v %v", r, err)
	}
	if r, err := (DERP{}).Region(); r != nil || err != nil {
		t.Fatalf("zero DERP: %v %v", r, err)
	}
}

func makeTestAddr(node *tailcfg.DERPNode) tailcat.Addr {
	ci := tailcat.ConnInfo{
		ServerPublic: tailcat.NodePublic{NodePublic: key.NewNode().Public()},
		Region: []*tailcfg.DERPRegion{{
			RegionID:   900,
			RegionCode: "dawn",
			RegionName: "dawnop",
			Nodes:      []*tailcfg.DERPNode{node},
		}},
	}
	return ci.Addr()
}

func TestCheckAddrRelayIPAndSTUN(t *testing.T) {
	hostDERP := DERP{HostPort: "derp.example:8443", CertPin: "sha256-raw:ab", STUNPort: 3478}
	// Legitimate hostname address passes (both explicit 3478 and default 0 STUNPort).
	for _, sp := range []int{0, 3478} {
		addr := makeTestAddr(&tailcfg.DERPNode{
			Name: "dawn1", RegionID: 900, HostName: "derp.example",
			CertName: "sha256-raw:ab", DERPPort: 8443, STUNPort: sp,
		})
		if err := CheckAddrRelay(addr, hostDERP); err != nil {
			t.Fatalf("legitimate host addr (stun=%d) rejected: %v", sp, err)
		}
	}

	// Legitimate IPv4 literal address passes (matching IPv4/IPv6="none" or empty).
	ipDERP := DERP{HostPort: "127.0.0.1:8443", CertPin: "sha256-raw:ab", STUNPort: 13478}
	ipRegion, err := ipDERP.Region()
	if err != nil {
		t.Fatal(err)
	}
	if err := CheckAddrRelay(makeTestAddr(ipRegion.Nodes[0]), ipDERP); err != nil {
		t.Fatalf("legitimate IPv4 addr rejected: %v", err)
	}
	// Empty IPv4/IPv6 on IP literal also passes.
	if err := CheckAddrRelay(makeTestAddr(&tailcfg.DERPNode{
		Name: "dawn1", RegionID: 900, HostName: "127.0.0.1",
		CertName: "sha256-raw:ab", DERPPort: 8443, STUNPort: 13478,
	}), ipDERP); err != nil {
		t.Fatalf("empty IPv4/IPv6 on IPv4 literal rejected: %v", err)
	}

	// Spoofed fields must all be rejected.
	cases := []struct {
		name string
		want DERP
		node *tailcfg.DERPNode
	}{
		{
			name: "spoofed IPv4 on hostname relay",
			want: hostDERP,
			node: &tailcfg.DERPNode{Name: "dawn1", RegionID: 900, HostName: "derp.example", CertName: "sha256-raw:ab", DERPPort: 8443, STUNPort: 3478, IPv4: "198.51.100.1"},
		},
		{
			name: "spoofed IPv6 on hostname relay",
			want: hostDERP,
			node: &tailcfg.DERPNode{Name: "dawn1", RegionID: 900, HostName: "derp.example", CertName: "sha256-raw:ab", DERPPort: 8443, STUNPort: 3478, IPv6: "2001:db8::1"},
		},
		{
			name: "spoofed IPv4 on IP literal relay",
			want: ipDERP,
			node: &tailcfg.DERPNode{Name: "dawn1", RegionID: 900, HostName: "127.0.0.1", CertName: "sha256-raw:ab", DERPPort: 8443, STUNPort: 13478, IPv4: "198.51.100.1", IPv6: "none"},
		},
		{
			name: "spoofed IPv6 on IP literal relay",
			want: ipDERP,
			node: &tailcfg.DERPNode{Name: "dawn1", RegionID: 900, HostName: "127.0.0.1", CertName: "sha256-raw:ab", DERPPort: 8443, STUNPort: 13478, IPv4: "127.0.0.1", IPv6: "2001:db8::1"},
		},
		{
			name: "spoofed STUNPort",
			want: hostDERP,
			node: &tailcfg.DERPNode{Name: "dawn1", RegionID: 900, HostName: "derp.example", CertName: "sha256-raw:ab", DERPPort: 8443, STUNPort: 9999},
		},
		{
			name: "disabled STUNPort when expected enabled",
			want: hostDERP,
			node: &tailcfg.DERPNode{Name: "dawn1", RegionID: 900, HostName: "derp.example", CertName: "sha256-raw:ab", DERPPort: 8443, STUNPort: -1},
		},
		{
			name: "enabled STUNPort when expected disabled",
			want: DERP{HostPort: "derp.example:8443", CertPin: "sha256-raw:ab", STUNPort: -1},
			node: &tailcfg.DERPNode{Name: "dawn1", RegionID: 900, HostName: "derp.example", CertName: "sha256-raw:ab", DERPPort: 8443, STUNPort: 3478},
		},
		{
			name: "InsecureForTests set",
			want: hostDERP,
			node: &tailcfg.DERPNode{Name: "dawn1", RegionID: 900, HostName: "derp.example", CertName: "sha256-raw:ab", DERPPort: 8443, STUNPort: 3478, InsecureForTests: true},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if err := CheckAddrRelay(makeTestAddr(tc.node), tc.want); err == nil {
				t.Errorf("%s: expected error, got nil", tc.name)
			}
		})
	}
}

// With a live ssh session, cancelling Forward and closing the remote must both
// return promptly (this used to hang: the relay loops of an open session were
// never told to stop).
func TestShutdownWithLiveSessionIsBounded(t *testing.T) {
	for _, forceDERP := range []bool{false, true} {
		name := "direct"
		if forceDERP {
			name = "derp"
		}
		t.Run(name, func(t *testing.T) {
			if forceDERP {
				t.Setenv("TS_DEBUG_ALWAYS_USE_DERP", "1")
			}
			d := localDERP(t)
			good := signer(t)
			ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
			defer cancel()
			r, err := Start(ctx, d, nil, nil)
			if err != nil {
				t.Fatal(err)
			}
			s, err := sshd.New([]ssh.PublicKey{good.PublicKey()})
			if err != nil {
				t.Fatal(err)
			}
			s.Logf = func(string, ...any) {}
			s.Attach(r.Listener)
			go func() { _ = s.Serve() }()

			ln, err := net.Listen("tcp", "127.0.0.1:0")
			if err != nil {
				t.Fatal(err)
			}
			fctx, stop := context.WithCancel(context.Background())
			fdone := make(chan struct{})
			go func() { defer close(fdone); _ = Forward(fctx, NewClient(r.Addr, d, nil), ln, nil) }()

			cl, err := dialSSH(ln.Addr().String(), good)
			if err != nil {
				t.Fatal(err)
			}
			defer cl.Close()
			sess, err := cl.NewSession()
			if err != nil {
				t.Fatal(err)
			}
			if err := sess.Start("sleep 60"); err != nil {
				t.Fatal(err)
			}
			time.Sleep(500 * time.Millisecond)

			t0 := time.Now()
			stop()
			select {
			case <-fdone:
			case <-time.After(8 * time.Second):
				t.Fatal("Forward still running 8 s after cancel with a live session")
			}
			t.Logf("Forward returned after %v", time.Since(t0))

			t0 = time.Now()
			done := make(chan struct{})
			go func() { s.Close(); _ = r.Close(); close(done) }()
			select {
			case <-done:
			case <-time.After(8 * time.Second):
				t.Fatal("remote close still running 8 s after start with a live session")
			}
			t.Logf("remote closed after %v", time.Since(t0))
		})
	}
}

// Path status comes from tailscale's status API: with direct paths forbidden
// both ends must report the relay, not a direct endpoint.
func TestPathReportsRelayWhenForced(t *testing.T) {
	t.Setenv("TS_DEBUG_ALWAYS_USE_DERP", "1")
	d := localDERP(t)
	good := signer(t)
	r := startRemote(t, d, nil, good.PublicKey())
	c := NewClient(r.Addr, d, nil)
	defer BoundedClose(c)
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	if _, err := c.Ping(ctx); err != nil {
		t.Fatal(err)
	}
	p, err := ClientPath(ctx, c)
	if err != nil {
		t.Fatal(err)
	}
	if p.Direct() || p.Relay == "" || p.RTT <= 0 {
		t.Fatalf("client path = %+v, want relayed with an rtt", p)
	}
	ps := r.Paths()
	if len(ps) != 1 || ps[0].Direct() || ps[0].Relay == "" {
		t.Fatalf("remote paths = %+v, want one relayed client", ps)
	}
	t.Log(p.String(), "|", ps[0].String())
}
