package state

import (
	"bufio"
	"crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"fmt"
	"net"
	"strings"
	"time"
)

// A tiny loopback control channel between `join` (server) and `leave` or
// `status` (clients). It replaces pid based signalling, which is unreliable
// across platforms and dangerous when a stale pid has been reused. A request is
// one line "<secret> <command>"; the reply is one line.

// NewSecret returns a random shared secret.
func NewSecret() (string, error) {
	b := make([]byte, 16)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

// Listen opens the control listener on a free loopback port.
func Listen() (net.Listener, int, error) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return nil, 0, err
	}
	return ln, ln.Addr().(*net.TCPAddr).Port, nil
}

// Serve answers control requests until ln is closed. Commands: "ping" replies
// "pong", "quit" calls onQuit and replies "bye". Anything else is refused.
func Serve(ln net.Listener, secret string, onQuit func()) {
	for {
		c, err := ln.Accept()
		if err != nil {
			return
		}
		go func() {
			defer c.Close()
			_ = c.SetDeadline(time.Now().Add(5 * time.Second))
			line, err := bufio.NewReaderSize(c, 256).ReadString('\n')
			if err != nil {
				return
			}
			sec, cmd, _ := strings.Cut(strings.TrimSpace(line), " ")
			if subtle.ConstantTimeCompare([]byte(sec), []byte(secret)) != 1 {
				_, _ = fmt.Fprintln(c, "denied")
				return
			}
			switch cmd {
			case "ping":
				_, _ = fmt.Fprintln(c, "pong")
			case "quit":
				_, _ = fmt.Fprintln(c, "bye")
				onQuit()
			default:
				_, _ = fmt.Fprintln(c, "unknown")
			}
		}()
	}
}

// Call sends one command to a running instance and returns its reply.
func Call(port int, secret, cmd string) (string, error) {
	c, err := net.DialTimeout("tcp", fmt.Sprintf("127.0.0.1:%d", port), 2*time.Second)
	if err != nil {
		return "", err
	}
	defer c.Close()
	_ = c.SetDeadline(time.Now().Add(5 * time.Second))
	if _, err := fmt.Fprintf(c, "%s %s\n", secret, cmd); err != nil {
		return "", err
	}
	line, err := bufio.NewReader(c).ReadString('\n')
	return strings.TrimSpace(line), err
}

// Alive reports whether the recorded instance still answers.
func (s State) Alive() bool {
	if s.CtlPort == 0 {
		return false
	}
	r, err := Call(s.CtlPort, s.CtlSecret, "ping")
	return err == nil && r == "pong"
}
