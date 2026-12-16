package sshd

import (
	"crypto/ed25519"
	"crypto/rand"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/pkg/sftp"
	"golang.org/x/crypto/ssh"
)

func newSigner(t *testing.T) ssh.Signer {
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

func startServer(t *testing.T, allowed ssh.PublicKey) (addr string) {
	t.Helper()
	s, err := New([]ssh.PublicKey{allowed})
	if err != nil {
		t.Fatal(err)
	}
	s.Logf = func(string, ...any) {}
	port, err := s.Listen("127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	go func() { _ = s.Serve() }()
	t.Cleanup(s.Close)
	return fmt.Sprintf("127.0.0.1:%d", port)
}

func dial(addr string, signer ssh.Signer) (*ssh.Client, error) {
	return ssh.Dial("tcp", addr, &ssh.ClientConfig{
		User:            "u",
		Auth:            []ssh.AuthMethod{ssh.PublicKeys(signer)},
		HostKeyCallback: ssh.InsecureIgnoreHostKey(),
	})
}

func TestAuthorizedKeyCanExec(t *testing.T) {
	good := newSigner(t)
	addr := startServer(t, good.PublicKey())
	c, err := dial(addr, good)
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	sess, err := c.NewSession()
	if err != nil {
		t.Fatal(err)
	}
	defer sess.Close()
	out, err := sess.Output("echo ok")
	if err != nil || strings.TrimSpace(string(out)) != "ok" {
		t.Fatalf("exec: %q %v", out, err)
	}
	// Exit status is reported.
	s2, _ := c.NewSession()
	defer s2.Close()
	err = s2.Run("exit 3")
	if ee, ok := err.(*ssh.ExitError); !ok || ee.ExitStatus() != 3 {
		t.Fatalf("exit status: %v", err)
	}
}

func TestUnauthorizedKeyRejected(t *testing.T) {
	good, bad := newSigner(t), newSigner(t)
	addr := startServer(t, good.PublicKey())
	if c, err := dial(addr, bad); err == nil {
		c.Close()
		t.Fatal("unauthorized key was accepted")
	}
	// Password auth is not offered at all.
	c, err := ssh.Dial("tcp", addr, &ssh.ClientConfig{
		User:            "u",
		Auth:            []ssh.AuthMethod{ssh.Password("x")},
		HostKeyCallback: ssh.InsecureIgnoreHostKey(),
	})
	if err == nil {
		c.Close()
		t.Fatal("password auth was accepted")
	}
}

func TestPTYShellAndForwardingRefused(t *testing.T) {
	good := newSigner(t)
	addr := startServer(t, good.PublicKey())
	c, err := dial(addr, good)
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()

	s1, _ := c.NewSession()
	defer s1.Close()
	if err := s1.RequestPty("xterm", 24, 80, ssh.TerminalModes{}); err == nil {
		t.Error("pty request was accepted")
	}
	s2, _ := c.NewSession()
	defer s2.Close()
	if err := s2.Shell(); err == nil {
		t.Error("shell request was accepted")
	}
	if l, err := c.Dial("tcp", "127.0.0.1:22"); err == nil {
		l.Close()
		t.Error("direct-tcpip was accepted")
	}
	if l, err := c.Listen("tcp", "127.0.0.1:0"); err == nil {
		l.Close()
		t.Error("tcpip-forward was accepted")
	}
}

func TestSFTP(t *testing.T) {
	good := newSigner(t)
	addr := startServer(t, good.PublicKey())
	c, err := dial(addr, good)
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	cl, err := sftp.NewClient(c)
	if err != nil {
		t.Fatal(err)
	}
	defer cl.Close()
	p := filepath.Join(t.TempDir(), "f.txt")
	f, err := cl.Create(p)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := f.Write([]byte("hello")); err != nil {
		t.Fatal(err)
	}
	f.Close()
	b, err := os.ReadFile(p)
	if err != nil || string(b) != "hello" {
		t.Fatalf("file: %q %v", b, err)
	}
}

func TestNewRequiresKeys(t *testing.T) {
	if _, err := New(nil); err == nil {
		t.Error("expected error for empty key set")
	}
}

func TestParseAuthorizedKeys(t *testing.T) {
	k := ssh.MarshalAuthorizedKey(newSigner(t).PublicKey())
	keys, err := ParseAuthorizedKeys([]string{"# c\n" + string(k) + "\n", string(k)})
	if err != nil || len(keys) != 2 {
		t.Fatalf("got %d keys, %v", len(keys), err)
	}
	if _, err := ParseAuthorizedKeys([]string{"ssh-ed25519 notbase64!!"}); err == nil {
		t.Error("expected error for bad key")
	}
}
