// Package sshd is a deliberately small SSH server for "dawnnet join --remote".
//
// It accepts public-key logins from a fixed key set and offers exactly two
// things on a session channel: "exec" (run one command, no terminal) and the
// "sftp" subsystem. Everything else is refused: PTY, interactive shell, env,
// agent forwarding, X11, port forwarding (direct-tcpip, tcpip-forward) and
// password or keyboard-interactive auth. The host key is generated fresh on
// every start, so the fingerprint is printed for the operator to compare.
package sshd

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"os/exec"
	"strings"
	"sync"
	"time"

	"github.com/pkg/sftp"
	"golang.org/x/crypto/ssh"
)

// ParseAuthorizedKeys parses authorized_keys style lines. Blank lines and
// comments are skipped; any other unparsable line is an error so a typo in the
// server settings cannot silently shrink the key set.
func ParseAuthorizedKeys(lines []string) ([]ssh.PublicKey, error) {
	var keys []ssh.PublicKey
	for _, text := range lines {
		for _, line := range strings.Split(text, "\n") {
			line = strings.TrimSpace(line)
			if line == "" || strings.HasPrefix(line, "#") {
				continue
			}
			k, _, _, _, err := ssh.ParseAuthorizedKey([]byte(line))
			if err != nil {
				return nil, fmt.Errorf("bad authorized key %q: %w", shorten(line), err)
			}
			keys = append(keys, k)
		}
	}
	return keys, nil
}

func shorten(s string) string {
	if len(s) > 40 {
		return s[:40] + "..."
	}
	return s
}

// Server is the SSH endpoint.
type Server struct {
	cfg    *ssh.ServerConfig
	keysMu sync.RWMutex
	keys   map[string]struct{} // marshaled public keys that may log in
	ln     net.Listener
	// Fingerprint is the SHA256 fingerprint of this run's host key.
	Fingerprint string
	// HostKey is this run's host public key as an authorized_keys style line
	// ("ssh-ed25519 AAAA..."), which is also what a known_hosts entry needs.
	HostKey string
	// Logf receives one line per login and per refused request.
	Logf func(format string, args ...any)

	mu     sync.Mutex
	conns  map[net.Conn]struct{}
	closed bool
	wg     sync.WaitGroup
}

// New builds a server that accepts only the given keys. At least one key is
// required: an empty set would be a server nobody can use.
func New(keys []ssh.PublicKey) (*Server, error) {
	if len(keys) == 0 {
		return nil, errors.New("no authorized keys: the server did not provide any ssh key for --remote")
	}
	_, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		return nil, err
	}
	signer, err := ssh.NewSignerFromKey(priv)
	if err != nil {
		return nil, err
	}
	s := &Server{
		keys:        map[string]struct{}{},
		Fingerprint: ssh.FingerprintSHA256(signer.PublicKey()),
		HostKey:     strings.TrimSpace(string(ssh.MarshalAuthorizedKey(signer.PublicKey()))),
		Logf:        log.Printf,
		conns:       map[net.Conn]struct{}{},
	}
	s.SetKeys(keys)
	s.cfg = &ssh.ServerConfig{
		MaxAuthTries: 3,
		PublicKeyCallback: func(c ssh.ConnMetadata, key ssh.PublicKey) (*ssh.Permissions, error) {
			s.keysMu.RLock()
			_, ok := s.keys[string(key.Marshal())]
			s.keysMu.RUnlock()
			if ok {
				return &ssh.Permissions{}, nil
			}
			return nil, errors.New("unauthorized key")
		},
	}
	s.cfg.AddHostKey(signer)
	return s, nil
}

// SetKeys replaces the set of keys that may log in. Later logins use the new
// set; sessions already open are not touched.
func (s *Server) SetKeys(keys []ssh.PublicKey) {
	m := make(map[string]struct{}, len(keys))
	for _, k := range keys {
		m[string(k.Marshal())] = struct{}{}
	}
	s.keysMu.Lock()
	s.keys = m
	s.keysMu.Unlock()
}

// Listen binds addr (use 127.0.0.1:0 for a free port) and returns the port.
func (s *Server) Listen(addr string) (int, error) {
	ln, err := net.Listen("tcp", addr)
	if err != nil {
		return 0, err
	}
	s.ln = ln
	return ln.Addr().(*net.TCPAddr).Port, nil
}

// Attach uses an existing listener (for example a tailcat one) instead of
// binding a TCP port with Listen. Close closes it.
func (s *Server) Attach(ln net.Listener) { s.ln = ln }

// Serve accepts connections until Close.
func (s *Server) Serve() error {
	for {
		c, err := s.ln.Accept()
		if err != nil {
			s.mu.Lock()
			closed := s.closed
			s.mu.Unlock()
			if closed {
				return nil
			}
			return err
		}
		s.mu.Lock()
		if s.closed {
			s.mu.Unlock()
			_ = c.Close()
			return nil
		}
		s.conns[c] = struct{}{}
		s.wg.Add(1)
		s.mu.Unlock()
		go func() {
			defer s.wg.Done()
			s.handle(c)
			s.mu.Lock()
			delete(s.conns, c)
			s.mu.Unlock()
		}()
	}
}

// Close stops listening and drops live connections.
func (s *Server) Close() {
	s.mu.Lock()
	s.closed = true
	if s.ln != nil {
		_ = s.ln.Close()
	}
	for c := range s.conns {
		_ = c.Close()
	}
	s.mu.Unlock()
	s.wg.Wait()
}

func (s *Server) handle(nc net.Conn) {
	defer nc.Close()
	// Bound the handshake so a silent peer cannot pin a goroutine.
	_ = nc.SetDeadline(time.Now().Add(20 * time.Second))
	sc, chans, reqs, err := ssh.NewServerConn(nc, s.cfg)
	if err != nil {
		return
	}
	_ = nc.SetDeadline(time.Time{})
	defer sc.Close()
	s.Logf("ssh login from %s", sc.RemoteAddr())

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go func() {
		// Global requests (tcpip-forward, keepalive, ...) are all refused.
		for r := range reqs {
			if r.WantReply {
				_ = r.Reply(false, nil)
			}
		}
	}()
	var wg sync.WaitGroup
	for nch := range chans {
		if nch.ChannelType() != "session" {
			_ = nch.Reject(ssh.UnknownChannelType, "only session channels are supported")
			continue
		}
		ch, creqs, err := nch.Accept()
		if err != nil {
			continue
		}
		wg.Add(1)
		go func() {
			defer wg.Done()
			s.session(ctx, ch, creqs)
		}()
	}
	cancel()
	wg.Wait()
}

type execMsg struct{ Command string }
type subsysMsg struct{ Name string }
type exitMsg struct{ Status uint32 }

func (s *Server) session(ctx context.Context, ch ssh.Channel, reqs <-chan *ssh.Request) {
	defer ch.Close()
	for r := range reqs {
		switch r.Type {
		case "exec":
			var m execMsg
			if ssh.Unmarshal(r.Payload, &m) != nil || strings.TrimSpace(m.Command) == "" {
				reply(r, false)
				continue
			}
			reply(r, true)
			code := runCommand(ctx, m.Command, ch)
			_, _ = ch.SendRequest("exit-status", false, ssh.Marshal(exitMsg{Status: code}))
			return
		case "subsystem":
			var m subsysMsg
			if ssh.Unmarshal(r.Payload, &m) != nil || m.Name != "sftp" {
				reply(r, false)
				continue
			}
			reply(r, true)
			srv, err := sftp.NewServer(ch)
			if err != nil {
				s.Logf("sftp: %v", err)
				return
			}
			if err := srv.Serve(); err != nil && !errors.Is(err, io.EOF) {
				s.Logf("sftp: %v", err)
			}
			_ = srv.Close()
			return
		default:
			// pty-req, shell, env, x11-req, auth-agent-req, window-change, ...
			s.Logf("ssh refused %q request", r.Type)
			reply(r, false)
		}
	}
}

func reply(r *ssh.Request, ok bool) {
	if r.WantReply {
		_ = r.Reply(ok, nil)
	}
}

// runCommand runs one command line through the platform shell and wires it to
// the channel. It returns the exit status to report.
func runCommand(ctx context.Context, command string, ch ssh.Channel) uint32 {
	cmd := shellCommand(ctx, command)
	cmd.Stdin = ch
	cmd.Stdout = ch
	cmd.Stderr = ch.Stderr()
	// If the command exits but the client keeps stdin open, do not wait for it.
	cmd.WaitDelay = 2 * time.Second
	err := cmd.Run()
	if err == nil {
		return 0
	}
	var ee *exec.ExitError
	if errors.As(err, &ee) && ee.ExitCode() >= 0 {
		return uint32(ee.ExitCode())
	}
	_, _ = fmt.Fprintf(ch.Stderr(), "dawnnet: %v\n", err)
	return 255
}
