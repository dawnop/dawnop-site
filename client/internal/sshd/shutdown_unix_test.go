//go:build !windows

package sshd

import (
	"fmt"
	"testing"
	"time"

	"golang.org/x/crypto/ssh"
)

// Close with a live exec session must be quick and must not leave the
// command's own children behind (sh -c "sleep 60" has a grandchild).
func TestCloseWithLiveSessionIsPrompt(t *testing.T) {
	signer := newSigner(t)
	s, err := New([]ssh.PublicKey{signer.PublicKey()})
	if err != nil {
		t.Fatal(err)
	}
	s.Logf = func(string, ...any) {}
	port, err := s.Listen("127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	go func() { _ = s.Serve() }()
	c, err := dial(fmt.Sprintf("127.0.0.1:%d", port), signer)
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	sess, err := c.NewSession()
	if err != nil {
		t.Fatal(err)
	}
	defer sess.Close()
	if err := sess.Start("sleep 60; echo done"); err != nil {
		t.Fatal(err)
	}
	time.Sleep(500 * time.Millisecond)
	t0 := time.Now()
	s.Close()
	if d := time.Since(t0); d > 1500*time.Millisecond {
		t.Fatalf("Close took %v with a live session, want well under the 2 s WaitDelay", d)
	}
}
