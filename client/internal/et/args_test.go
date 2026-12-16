package et

import (
	"slices"
	"strings"
	"testing"
)

func flagValue(a []string, name string) (string, bool) {
	i := slices.Index(a, name)
	if i < 0 || i+1 >= len(a) {
		return "", false
	}
	return a[i+1], true
}

func TestArgsDefault(t *testing.T) {
	a := Args(Config{NetworkName: "net", Peers: []string{"tcp://1.2.3.4:11010", "udp://1.2.3.4:11010"}, RPCPort: 15999}, "")
	for _, want := range [][2]string{
		{"--network-name", "net"},
		{"--secure-mode", "true"},
		{"--no-tun", "true"},
		{"-r", "15999"},
		{"--tcp-whitelist", "1"},
		{"--udp-whitelist", "1"},
		{"--rpc-portal-whitelist", "127.0.0.1/32,::1/128"},
	} {
		if v, ok := flagValue(a, want[0]); !ok || v != want[1] {
			t.Errorf("%s = %q (found %v), want %q; args %v", want[0], v, ok, want[1], a)
		}
	}
	if !slices.Contains(a, "--no-listener") || !slices.Contains(a, "-d") {
		t.Errorf("missing --no-listener or -d: %v", a)
	}
	// Both peers, each behind its own -p.
	n := 0
	for i, x := range a {
		if x == "-p" {
			n++
			if !strings.Contains(a[i+1], "1.2.3.4") {
				t.Errorf("peer value %q", a[i+1])
			}
		}
	}
	if n != 2 {
		t.Errorf("got %d -p flags, want 2", n)
	}
	// No credential, no secret, no bind-device override, no config file.
	joined := strings.Join(a, " ")
	for _, bad := range []string{"--credential", "--network-secret", "--bind-device", "-c "} {
		if strings.Contains(joined, bad) {
			t.Errorf("unexpected %q in %v", bad, a)
		}
	}
}

func TestArgsRemoteTunBind(t *testing.T) {
	a := Args(Config{NetworkName: "n", RPCPort: 1, SSHPort: 2222, TUN: true, NoBindDevice: true}, "/tmp/c.toml")
	if v, _ := flagValue(a, "--tcp-whitelist"); v != "2222" {
		t.Errorf("tcp whitelist %q, want only the ssh port", v)
	}
	if slices.Contains(a, "--no-tun") {
		t.Errorf("--no-tun present with TUN: %v", a)
	}
	if v, _ := flagValue(a, "--bind-device"); v != "false" {
		t.Errorf("bind-device %q", v)
	}
	if v, _ := flagValue(a, "-c"); v != "/tmp/c.toml" {
		t.Errorf("config file %q", v)
	}
}

func TestTOML(t *testing.T) {
	if got := TOML(Config{}); got != "" {
		t.Errorf("no socks5 should give no file, got %q", got)
	}
	got := TOML(Config{Socks5Port: 1080})
	if got != "socks5_proxy = \"socks5://127.0.0.1:1080\"\n" {
		t.Errorf("toml %q", got)
	}
	got = TOML(Config{Socks5Port: 1080, Socks5Host: "0.0.0.0"})
	if got != "socks5_proxy = \"socks5://0.0.0.0:1080\"\n" {
		t.Errorf("toml %q", got)
	}
}

func TestEnv(t *testing.T) {
	env := Env([]string{"PATH=/bin", "ET_NETWORK_SECRET=evil", "et_socks5=1", "HOME=/h"}, "CRED")
	if !slices.Contains(env, "ET_CREDENTIAL=CRED") || !slices.Contains(env, "PATH=/bin") {
		t.Errorf("env %v", env)
	}
	for _, kv := range env {
		if strings.HasPrefix(strings.ToUpper(kv), "ET_") && kv != "ET_CREDENTIAL=CRED" {
			t.Errorf("inherited ET_ variable survived: %s", kv)
		}
	}
}
