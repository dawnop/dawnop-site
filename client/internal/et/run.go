package et

import (
	"bufio"
	"bytes"
	"compress/gzip"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"
)

// maxBinary bounds a decompressed bundled file (the largest is ~25 MB).
const maxBinary = 256 << 20

func exeName(base string) string {
	if runtime.GOOS == "windows" {
		return base + ".exe"
	}
	return base
}

// Embedded reports whether this build carries an EasyTier to run. Support
// files alone (a lone wintun.dll) do not count: Windows builds bundle no
// easytier-core/easytier-cli at all, see scripts/fetch-easytier.sh and
// THIRD_PARTY/README.md for why.
func Embedded() bool {
	if binDir == "" {
		return false
	}
	_, err := fs.Stat(binFS, binDir+"/"+exeName("easytier-core")+".gz")
	return err == nil
}

// Extract unpacks the bundled binaries into dir (created 0700 by the caller)
// and returns the paths of easytier-core and easytier-cli. Support files such
// as wintun.dll land next to them, where the Windows loader looks first.
func Extract(dir string) (core, cli string, err error) {
	if !Embedded() {
		if runtime.GOOS == "windows" {
			return "", "", errors.New("this Windows build does not bundle EasyTier (its official Packet.dll dependency may not be redistributed). Install Npcap, download the official easytier-core.exe and easytier-cli.exe into one folder, and pass --easytier-bin <folder>\\easytier-core.exe")
		}
		return "", "", errors.New("this build has no bundled EasyTier; pass --easytier-bin")
	}
	ents, err := binFS.ReadDir(binDir)
	if err != nil {
		return "", "", err
	}
	for _, e := range ents {
		name := e.Name()
		if e.IsDir() || !strings.HasSuffix(name, ".gz") {
			continue
		}
		out := filepath.Join(dir, strings.TrimSuffix(name, ".gz"))
		if err := inflate(binFS, binDir+"/"+name, out); err != nil {
			return "", "", fmt.Errorf("unpack %s: %w", name, err)
		}
	}
	return filepath.Join(dir, exeName("easytier-core")), filepath.Join(dir, exeName("easytier-cli")), nil
}

func inflate(fsys fs.FS, src, dst string) error {
	f, err := fsys.Open(src)
	if err != nil {
		return err
	}
	defer f.Close()
	zr, err := gzip.NewReader(f)
	if err != nil {
		return err
	}
	defer zr.Close()
	out, err := os.OpenFile(dst, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o700)
	if err != nil {
		return err
	}
	n, err := io.Copy(out, io.LimitReader(zr, maxBinary+1))
	if cerr := out.Close(); err == nil {
		err = cerr
	}
	if err == nil && n > maxBinary {
		err = errors.New("file too large")
	}
	return err
}

// CLIBesideCore finds easytier-cli next to an explicitly given core binary.
func CLIBesideCore(core string) (string, error) {
	cli := filepath.Join(filepath.Dir(core), exeName("easytier-cli"))
	if _, err := os.Stat(cli); err != nil {
		return "", fmt.Errorf("easytier-cli not found next to %s: %w", core, err)
	}
	return cli, nil
}

// FreePort returns a currently free loopback TCP port.
func FreePort() (int, error) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return 0, err
	}
	defer l.Close()
	return l.Addr().(*net.TCPAddr).Port, nil
}

// Proc is a running easytier-core.
type Proc struct {
	Cmd  *exec.Cmd
	done chan struct{}
	err  error
}

// Start launches easytier-core and forwards its output, line by line, to out
// with a prefix.
func Start(core string, args, env []string, out io.Writer) (*Proc, error) {
	cmd := exec.Command(core, args...)
	cmd.Env = env
	pr, pw := io.Pipe()
	cmd.Stdout = pw
	cmd.Stderr = pw
	setProcAttr(cmd)
	if err := cmd.Start(); err != nil {
		return nil, err
	}
	p := &Proc{Cmd: cmd, done: make(chan struct{})}
	go func() {
		sc := bufio.NewScanner(pr)
		for sc.Scan() {
			_, _ = fmt.Fprintf(out, "[easytier] %s\n", sc.Text())
		}
	}()
	go func() {
		p.err = cmd.Wait()
		_ = pw.Close()
		close(p.done)
	}()
	return p, nil
}

// Done is closed when the process has exited.
func (p *Proc) Done() <-chan struct{} { return p.done }

// Err is the exit error, valid after Done is closed.
func (p *Proc) Err() error { return p.err }

// Stop asks the process to exit and kills it after a grace period.
func (p *Proc) Stop(grace time.Duration) {
	select {
	case <-p.done:
		return
	default:
	}
	interrupt(p.Cmd.Process)
	select {
	case <-p.done:
	case <-time.After(grace):
		_ = p.Cmd.Process.Kill()
		<-p.done
	}
}

// CLI runs easytier-cli against a local instance.
type CLI struct {
	Path    string
	RPCPort int
}

func (c CLI) run(ctx context.Context, args ...string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	full := append([]string{"-p", "127.0.0.1:" + strconv.Itoa(c.RPCPort), "-o", "json"}, args...)
	cmd := exec.CommandContext(ctx, c.Path, full...)
	setProcAttr(cmd)
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	out, err := cmd.Output()
	if err != nil {
		return nil, fmt.Errorf("easytier-cli %s: %w: %s", args[0], err, firstLine(stderr.String()))
	}
	return out, nil
}

func firstLine(s string) string {
	s = strings.TrimSpace(s)
	if i := strings.IndexByte(s, '\n'); i >= 0 {
		return s[:i]
	}
	return s
}

// Status is what dawnnet shows about the running instance.
type Status struct {
	VirtualIP string // empty until DHCP has assigned one
	Peers     int    // other nodes visible in the network
	Version   string
}

// ParseNode extracts the virtual IPv4 address (without the prefix length) from
// `easytier-cli -o json node`.
func ParseNode(b []byte) (ip, version string, err error) {
	var n struct {
		IPv4    string `json:"ipv4_addr"`
		Version string `json:"version"`
	}
	if err := json.Unmarshal(b, &n); err != nil {
		return "", "", err
	}
	ip = n.IPv4
	if i := strings.IndexByte(ip, '/'); i >= 0 {
		ip = ip[:i]
	}
	return ip, n.Version, nil
}

// ParsePeers counts the entries of `easytier-cli -o json peer` other than the
// local node. The server node is one of them, so a count above zero means the
// device is connected.
func ParsePeers(b []byte) (others int, err error) {
	var ps []struct {
		Cost string `json:"cost"`
	}
	if err := json.Unmarshal(b, &ps); err != nil {
		return 0, err
	}
	for _, p := range ps {
		if p.Cost != "Local" {
			others++
		}
	}
	return others, nil
}

// Status queries the instance.
func (c CLI) Status(ctx context.Context) (Status, error) {
	var s Status
	nb, err := c.run(ctx, "node")
	if err != nil {
		return s, err
	}
	if s.VirtualIP, s.Version, err = ParseNode(nb); err != nil {
		return s, err
	}
	pb, err := c.run(ctx, "peer")
	if err != nil {
		return s, err
	}
	if s.Peers, err = ParsePeers(pb); err != nil {
		return s, err
	}
	return s, nil
}

// WaitReady polls until the instance has a virtual IP and sees at least one
// other node, the timeout passes, or the process dies.
func (c CLI) WaitReady(ctx context.Context, p *Proc, timeout time.Duration) (Status, error) {
	deadline := time.Now().Add(timeout)
	var last Status
	var lastErr error
	for {
		select {
		case <-p.Done():
			return last, fmt.Errorf("easytier-core exited: %v", p.Err())
		case <-ctx.Done():
			return last, ctx.Err()
		default:
		}
		s, err := c.Status(ctx)
		if err == nil {
			last = s
			if s.VirtualIP != "" && s.Peers > 0 {
				return s, nil
			}
		} else {
			lastErr = err
		}
		if time.Now().After(deadline) {
			if lastErr != nil && last.VirtualIP == "" {
				return last, fmt.Errorf("timed out waiting for the network: %w", lastErr)
			}
			return last, errors.New("timed out waiting for a virtual IP and a connection to the server")
		}
		select {
		case <-time.After(500 * time.Millisecond):
		case <-ctx.Done():
			return last, ctx.Err()
		case <-p.Done():
		}
	}
}
