// Command dawnnet joins a dawnop network with a short join code.
//
//	dawnnet join <code> [--name N] [--server URL] [--tun] [--socks5 PORT]
//	                    [--remote] [--ssh-port N] [--easytier-bin PATH]
//	dawnnet status
//	dawnnet leave
//
// It wraps EasyTier (bundled, LGPL-3.0, see THIRD_PARTY/) and, with --remote,
// a small SSH server that only the administrator's keys can use.
package main

import (
	"context"
	"embed"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"os"
	"os/signal"
	"os/user"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/dawnop/dawnop-site/client/internal/et"
	"github.com/dawnop/dawnop-site/client/internal/joinapi"
	"github.com/dawnop/dawnop-site/client/internal/sshd"
	"github.com/dawnop/dawnop-site/client/internal/state"
	"github.com/dawnop/dawnop-site/client/internal/token"
)

// licenseFS carries the license texts so a copy of the binary alone is enough
// to satisfy the notices it must carry (MIT, LGPL-3.0 for the bundled EasyTier,
// the Go dependencies' licenses).
//
//go:embed LICENSE THIRD_PARTY
var licenseFS embed.FS

// version is set at build time with -ldflags "-X main.version=...".
var version = "dev"

const defaultServer = "https://dawnop.com"

const usage = `dawnnet ` + "%s" + `: join a dawnop network with a join code

usage:
  dawnnet join <code> [options]   join and stay connected until Ctrl-C
  dawnnet status                  show the running instance
  dawnnet leave                   stop the running instance
  dawnnet licenses                print the licenses of dawnnet and everything it bundles
  dawnnet version

join options:
  --name NAME          device name shown to the administrator (default: host name)
  --server URL         join service (default ` + defaultServer + `)
  --socks5 PORT        local SOCKS5 gateway into the network (default 1080, 0 = off)
  --tun                create a virtual network card instead (needs root/administrator)
  --remote             let the administrator run commands and use sftp on this machine
  --ssh-port PORT      local port of the --remote ssh server (default: a free port)
  --easytier-bin PATH  use this easytier-core instead of the bundled one
  --socks5-listen IP   address of the SOCKS5 gateway (default 127.0.0.1; 0.0.0.0 shares it with the LAN)
  --state-dir DIR      private directory for run state (default: user cache dir, or DAWNNET_STATE_DIR);
                       status and leave accept it too
  --bind-device=false  do not bind sockets to the physical network card (WSL2, tests)
` + tailcatUsage

func main() {
	os.Exit(run(os.Args[1:], os.Stdout, os.Stderr))
}

func run(args []string, stdout, stderr io.Writer) int {
	if len(args) == 0 {
		fmt.Fprintf(stderr, usage, version)
		return 2
	}
	var err error
	switch args[0] {
	case "join":
		err = cmdJoin(args[1:], stdout, stderr)
	case "status":
		err = cmdStatus(args[1:], stdout)
	case "leave":
		err = cmdLeave(args[1:], stdout)
	case "remote":
		err = cmdRemote(args[1:], stdout, stderr)
	case "connect":
		err = cmdConnect(args[1:], stdout, stderr)
	case "licenses", "--licenses":
		err = cmdLicenses(stdout)
	case "version", "--version", "-v":
		fmt.Fprintln(stdout, "dawnnet", version)
	case "help", "--help", "-h":
		fmt.Fprintf(stdout, usage, version)
	default:
		fmt.Fprintf(stderr, "unknown command %q\n\n", args[0])
		fmt.Fprintf(stderr, usage, version)
		return 2
	}
	if err != nil {
		fmt.Fprintln(stderr, "dawnnet:", err)
		return 1
	}
	return 0
}

type joinOpts struct {
	name, server, easytierBin string
	socks5, sshPort           int
	socks5Listen              string
	stateDir                  string
	tun, remote               bool
	bindDevice                bool
	readyTimeout              time.Duration
}

// parseJoin accepts the code before, between or after the flags, which the
// standard flag package does not do on its own.
func parseJoin(args []string, stderr io.Writer) (code string, o joinOpts, err error) {
	fs := flag.NewFlagSet("join", flag.ContinueOnError)
	fs.SetOutput(stderr)
	fs.StringVar(&o.name, "name", "", "")
	fs.StringVar(&o.server, "server", defaultServer, "")
	fs.StringVar(&o.easytierBin, "easytier-bin", "", "")
	fs.IntVar(&o.socks5, "socks5", 1080, "")
	fs.IntVar(&o.sshPort, "ssh-port", 0, "")
	fs.StringVar(&o.socks5Listen, "socks5-listen", "127.0.0.1", "")
	fs.StringVar(&o.stateDir, "state-dir", os.Getenv("DAWNNET_STATE_DIR"), "")
	fs.BoolVar(&o.tun, "tun", false, "")
	fs.BoolVar(&o.remote, "remote", false, "")
	fs.BoolVar(&o.bindDevice, "bind-device", true, "")
	fs.DurationVar(&o.readyTimeout, "ready-timeout", 90*time.Second, "")
	rest := args
	for {
		if err = fs.Parse(rest); err != nil {
			return
		}
		if fs.NArg() == 0 {
			break
		}
		if code != "" {
			err = fmt.Errorf("unexpected argument %q", fs.Arg(0))
			return
		}
		code = fs.Arg(0)
		rest = fs.Args()[1:]
	}
	if code == "" {
		err = errors.New("missing join code: dawnnet join ABCD-EFGH")
	}
	return
}

func cmdJoin(args []string, stdout, stderr io.Writer) (err error) {
	rawCode, o, err := parseJoin(args, stderr)
	if err != nil {
		return err
	}
	code, err := token.Normalize(rawCode)
	if err != nil {
		return err
	}
	if o.socks5 < 0 || o.socks5 > 65535 || o.sshPort < 0 || o.sshPort > 65535 {
		return errors.New("port out of range")
	}
	if net.ParseIP(o.socks5Listen) == nil {
		return fmt.Errorf("--socks5-listen must be an IP address, got %q", o.socks5Listen)
	}
	if ip := net.ParseIP(o.socks5Listen); !ip.IsLoopback() && o.socks5 > 0 {
		fmt.Fprintf(stderr, "warning: the SOCKS5 gateway listens on %s; anyone who can reach that address can use this network\n", o.socks5Listen)
	}
	if o.name == "" {
		o.name, _ = os.Hostname()
		if o.name == "" {
			o.name = "dawnnet-device"
		}
	}
	if o.tun {
		if err := checkTunPrivilege(); err != nil {
			return err
		}
	}

	if err := state.Init(o.stateDir, true); err != nil {
		return err
	}
	// One instance at a time. A recorded instance that no longer answers is a
	// leftover from a crash: clean it up and carry on.
	if st, lerr := state.Load(); lerr == nil {
		if st.Alive() {
			return errors.New("dawnnet is already running here; run `dawnnet leave` first")
		}
		if err := state.RemoveWork(st.WorkDir); err != nil {
			fmt.Fprintln(stderr, "warning:", err)
		}
		state.Remove()
	}
	if o.socks5 > 0 {
		if err := portFree(o.socks5); err != nil {
			return fmt.Errorf("socks5 port %d is not available (%v); choose another with --socks5", o.socks5, err)
		}
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	// Binaries first: a join code is a limited resource, so do not spend one on a
	// machine that cannot run EasyTier anyway (for example a Windows build
	// without a bundled EasyTier and no --easytier-bin).
	work, workName, err := state.NewWorkDir()
	if err != nil {
		return err
	}
	defer func() { _ = state.RemoveWork(workName) }()

	core, cli, err := locateBinaries(o.easytierBin, work)
	if err != nil {
		return err
	}
	if o.tun && runtime.GOOS == "windows" {
		if _, err := os.Stat(filepath.Join(filepath.Dir(core), "wintun.dll")); err != nil {
			return errors.New("--tun on Windows needs wintun.dll next to easytier-core; this build has none bundled, use the default SOCKS5 mode or place wintun.dll next to --easytier-bin")
		}
	}

	resp, err := joinapi.Join(ctx, joinapi.NewHTTPClient(), o.server, code, o.name)
	if err != nil {
		var ae *joinapi.APIError
		if errors.As(err, &ae) {
			if h := ae.Hint(); h != "" {
				return fmt.Errorf("%s (%d): %s", h, ae.Status, ae.Detail)
			}
		}
		return err
	}
	fmt.Fprintf(stdout, "joined as %q (device %s), network %q\n", o.name, resp.DeviceID, resp.NetworkName)

	cfg := et.Config{
		NetworkName:  resp.NetworkName,
		Peers:        resp.Peers,
		Hostname:     o.name,
		Socks5Port:   o.socks5,
		Socks5Host:   o.socks5Listen,
		TUN:          o.tun,
		NoBindDevice: !o.bindDevice,
	}

	var ssh *sshd.Server
	if o.remote {
		keys, err := sshd.ParseAuthorizedKeys(resp.SSHAuthorizedKeys)
		if err != nil {
			return err
		}
		ssh, err = sshd.New(keys)
		if err != nil {
			return err
		}
		ssh.Logf = func(f string, a ...any) { fmt.Fprintf(stderr, "[ssh] "+f+"\n", a...) }
		port, err := ssh.Listen("127.0.0.1:" + strconv.Itoa(o.sshPort))
		if err != nil {
			return fmt.Errorf("start ssh server: %w", err)
		}
		cfg.SSHPort = port
		go func() { _ = ssh.Serve() }()
		defer ssh.Close()
	}

	if cfg.RPCPort, err = et.FreePort(); err != nil {
		return err
	}
	tomlPath := ""
	if t := et.TOML(cfg); t != "" {
		tomlPath = filepath.Join(work, "dawnnet.toml")
		if err := os.WriteFile(tomlPath, []byte(t), 0o600); err != nil {
			return err
		}
	}

	proc, err := et.Start(core, et.Args(cfg, tomlPath), et.Env(os.Environ(), resp.Credential), stderr)
	if err != nil {
		return fmt.Errorf("start easytier-core: %w", err)
	}
	defer proc.Stop(5 * time.Second)

	ecli := et.CLI{Path: cli, RPCPort: cfg.RPCPort}
	fmt.Fprintln(stdout, "connecting ...")
	st, err := ecli.WaitReady(ctx, proc, o.readyTimeout)
	if err != nil {
		if ctx.Err() != nil {
			return nil
		}
		return err
	}

	// Control channel for `status` and `leave`.
	secret, err := state.NewSecret()
	if err != nil {
		return err
	}
	ctl, ctlPort, err := state.Listen()
	if err != nil {
		return err
	}
	defer ctl.Close()
	quit := make(chan struct{}, 1)
	go state.Serve(ctl, secret, func() {
		select {
		case quit <- struct{}{}:
		default:
		}
	})
	if err := state.Save(state.State{
		PID: os.Getpid(), CorePID: proc.Cmd.Process.Pid, WorkDir: workName, CLI: cli,
		RPCPort: cfg.RPCPort, Socks5Port: o.socks5, SSHPort: cfg.SSHPort,
		DeviceID: resp.DeviceID, Network: resp.NetworkName, ExpiresAt: resp.ExpiresAt,
		Server: o.server, CtlPort: ctlPort, CtlSecret: secret,
	}); err != nil {
		return err
	}
	defer state.Remove()

	printSummary(stdout, o, cfg, st, resp, ssh)

	select {
	case <-ctx.Done():
		fmt.Fprintln(stdout, "\nstopping ...")
	case <-quit:
		fmt.Fprintln(stdout, "stopping (leave requested) ...")
	case <-proc.Done():
		return fmt.Errorf("easytier-core exited: %v (the device credential may have expired or been revoked)", proc.Err())
	}
	return nil
}

func printSummary(w io.Writer, o joinOpts, cfg et.Config, st et.Status, resp *joinapi.Response, ssh *sshd.Server) {
	fmt.Fprintf(w, "\nconnected\n")
	fmt.Fprintf(w, "  virtual IP : %s\n", st.VirtualIP)
	if o.tun {
		fmt.Fprintf(w, "  mode       : virtual network card (TUN)\n")
	} else {
		fmt.Fprintf(w, "  mode       : user space, no network card\n")
	}
	if cfg.Socks5Port > 0 {
		fmt.Fprintf(w, "  socks5     : %s\n", net.JoinHostPort(o.socks5Listen, strconv.Itoa(cfg.Socks5Port)))
	}
	if resp.ExpiresAt > 0 {
		fmt.Fprintf(w, "  expires    : %s\n", time.Unix(resp.ExpiresAt, 0).Format("2006-01-02 15:04 MST"))
	}
	if ssh != nil {
		u := "<user>"
		if cu, err := user.Current(); err == nil {
			u = cu.Username
			if i := strings.LastIndexByte(u, '\\'); i >= 0 {
				u = u[i+1:]
			}
		}
		fmt.Fprintf(w, "  ssh        : 127.0.0.1:%d (exec and sftp only, no terminal)\n", cfg.SSHPort)
		fmt.Fprintf(w, "  host key   : %s (new on every start)\n", ssh.Fingerprint)
		fmt.Fprintf(w, "\nfrom a machine in the network:\n")
		fmt.Fprintf(w, "  ssh -o ProxyCommand=\"ncat --proxy 127.0.0.1:1080 --proxy-type socks5 %%h %%p\" \\\n")
		fmt.Fprintf(w, "      -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \\\n")
		fmt.Fprintf(w, "      -p %d %s@%s <cmd>\n", cfg.SSHPort, u, st.VirtualIP)
	}
	fmt.Fprintf(w, "\nPress Ctrl-C to leave.\n")
}

func locateBinaries(override, work string) (core, cli string, err error) {
	if override != "" {
		core = override
		if _, err := os.Stat(core); err != nil {
			return "", "", fmt.Errorf("--easytier-bin: %w", err)
		}
		cli, err = et.CLIBesideCore(core)
		return core, cli, err
	}
	return et.Extract(work)
}

func portFree(port int) error {
	l, err := net.Listen("tcp", "127.0.0.1:"+strconv.Itoa(port))
	if err != nil {
		return err
	}
	return l.Close()
}

// openState parses the optional --state-dir of status and leave and opens the
// state directory read-only: a missing directory just means nothing runs.
func openState(args []string) error {
	fs := flag.NewFlagSet("state", flag.ContinueOnError)
	dirFlag := fs.String("state-dir", os.Getenv("DAWNNET_STATE_DIR"), "")
	if err := fs.Parse(args); err != nil {
		return err
	}
	return state.Init(*dirFlag, false)
}

func staleCleanup(st state.State) {
	_ = state.RemoveWork(st.WorkDir)
	state.Remove()
}

func cmdStatus(args []string, stdout io.Writer) error {
	if err := openState(args); err != nil {
		return err
	}
	st, err := state.Load()
	if err != nil {
		return err
	}
	if !st.Alive() {
		staleCleanup(st)
		return state.ErrNone
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	s, err := et.CLI{Path: st.CLI, RPCPort: st.RPCPort}.Status(ctx)
	if err != nil {
		return err
	}
	fmt.Fprintf(stdout, "running (pid %d)\n", st.PID)
	fmt.Fprintf(stdout, "  network    : %s\n", st.Network)
	fmt.Fprintf(stdout, "  device     : %s\n", st.DeviceID)
	fmt.Fprintf(stdout, "  virtual IP : %s\n", s.VirtualIP)
	fmt.Fprintf(stdout, "  peers      : %d\n", s.Peers)
	if st.Socks5Port > 0 {
		fmt.Fprintf(stdout, "  socks5     : 127.0.0.1:%d\n", st.Socks5Port)
	}
	if st.SSHPort > 0 {
		fmt.Fprintf(stdout, "  ssh        : 127.0.0.1:%d\n", st.SSHPort)
	}
	if st.ExpiresAt > 0 {
		fmt.Fprintf(stdout, "  expires    : %s\n", time.Unix(st.ExpiresAt, 0).Format("2006-01-02 15:04 MST"))
	}
	return nil
}

// cmdLeave stops the local instance. The server has no self-service leave
// endpoint: the device credential stays valid until it expires or the
// administrator removes the device, so leaving only ends the local process.
func cmdLeave(args []string, stdout io.Writer) error {
	if err := openState(args); err != nil {
		return err
	}
	st, err := state.Load()
	if err != nil {
		return err
	}
	if !st.Alive() {
		staleCleanup(st)
		return state.ErrNone
	}
	if _, err := state.Call(st.CtlPort, st.CtlSecret, "quit"); err != nil {
		return err
	}
	deadline := time.Now().Add(20 * time.Second)
	for time.Now().Before(deadline) {
		if _, err := os.Stat(state.Path()); errors.Is(err, os.ErrNotExist) {
			fmt.Fprintln(stdout, "left the network")
			return nil
		}
		time.Sleep(200 * time.Millisecond)
	}
	return errors.New("the instance did not stop within 20 seconds")
}

// cmdLicenses prints dawnnet's own license, then the third-party notice, then
// every license text under THIRD_PARTY.
func cmdLicenses(w io.Writer) error {
	order := []string{"LICENSE", "THIRD_PARTY/README.md"}
	ents, err := licenseFS.ReadDir("THIRD_PARTY")
	if err != nil {
		return err
	}
	for _, e := range ents {
		if n := "THIRD_PARTY/" + e.Name(); !e.IsDir() && n != "THIRD_PARTY/README.md" {
			order = append(order, n)
		}
	}
	for _, name := range order {
		b, err := licenseFS.ReadFile(name)
		if err != nil {
			return err
		}
		fmt.Fprintf(w, "==================== %s ====================\n%s\n", name, b)
	}
	return nil
}
