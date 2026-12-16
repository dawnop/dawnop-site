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
	"golang.org/x/crypto/ssh"
	"tailscale.com/derp/derpserver"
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
