// Package et builds the easytier-core command line, extracts the bundled
// binaries and drives easytier-cli.
package et

import (
	"fmt"
	"net"
	"strconv"
	"strings"
)

// Config describes one easytier-core instance.
type Config struct {
	NetworkName string
	Peers       []string
	Hostname    string

	// RPCPort is the loopback management port used by easytier-cli.
	RPCPort int
	// Socks5Port, when non-zero, enables the SOCKS5 gateway.
	Socks5Port int
	// Socks5Host is the address the gateway listens on, 127.0.0.1 when empty.
	Socks5Host string
	// TUN creates a virtual network card (needs admin/root). Otherwise the
	// instance runs in user space (--no-tun).
	TUN bool
	// SSHPort is the local port of the embedded SSH server, 0 when --remote is
	// off. It is the only TCP port reachable from the virtual network.
	SSHPort int
	// NoBindDevice passes --bind-device false. Needed on some hosts (WSL2) where
	// binding sockets to a physical NIC breaks loopback and local tests.
	NoBindDevice bool
}

// dummyPort is whitelisted when nothing should be reachable: an empty
// whitelist means "allow all", so we list a port nobody listens on (tcpmux).
const dummyPort = "1"

// Args returns the easytier-core arguments. The credential is deliberately not
// among them (see Env): command lines are readable by every local user.
//
// Security notes:
//   - --secure-mode plus --credential is how a device joins without ever seeing
//     the network secret.
//   - --no-listener: a joiner never needs inbound peer connections, and it
//     avoids the default 11010 clash and firewall prompts.
//   - In no-TUN mode EasyTier forwards inbound virtual-network connections to
//     services on the local machine, loopback ones included. The TCP whitelist
//     closes that: only the SSH port (with --remote) is open, otherwise a port
//     nothing listens on. UDP is closed the same way.
//   - The RPC portal is restricted to loopback clients.
func Args(c Config, tomlPath string) []string {
	a := []string{
		"--network-name", c.NetworkName,
		"--secure-mode", "true",
		"--no-listener",
		"-d",
		"--console-log-level", "warn",
		"-r", strconv.Itoa(c.RPCPort),
		"--rpc-portal-whitelist", "127.0.0.1/32,::1/128",
	}
	if tomlPath != "" {
		a = append(a, "-c", tomlPath)
	}
	if !c.TUN {
		a = append(a, "--no-tun", "true")
	}
	if c.NoBindDevice {
		a = append(a, "--bind-device", "false")
	}
	if c.Hostname != "" {
		a = append(a, "--hostname", c.Hostname)
	}
	for _, p := range c.Peers {
		a = append(a, "-p", p)
	}
	tcp := dummyPort
	if c.SSHPort > 0 {
		tcp = strconv.Itoa(c.SSHPort)
	}
	a = append(a, "--tcp-whitelist", tcp, "--udp-whitelist", dummyPort)
	return a
}

// TOML returns the small config file passed with -c, or "" when none is
// needed. The SOCKS5 gateway lives here because the --socks5 flag always binds
// 0.0.0.0, which would hand an open proxy into the virtual network to anyone
// on the local LAN; the config file form takes a loopback address.
func TOML(c Config) string {
	if c.Socks5Port <= 0 {
		return ""
	}
	host := c.Socks5Host
	if host == "" {
		host = "127.0.0.1"
	}
	return fmt.Sprintf("socks5_proxy = %q\n", "socks5://"+net.JoinHostPort(host, strconv.Itoa(c.Socks5Port)))
}

// Env returns the child environment: the parent's, minus every ET_* variable
// (they would silently override our settings), plus the credential.
func Env(parent []string, credential string) []string {
	out := make([]string, 0, len(parent)+1)
	for _, kv := range parent {
		if strings.HasPrefix(strings.ToUpper(kv), "ET_") {
			continue
		}
		out = append(out, kv)
	}
	return append(out, "ET_CREDENTIAL="+credential)
}
