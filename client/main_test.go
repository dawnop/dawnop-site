package main

import (
	"io"
	"strings"
	"testing"
)

func TestParseJoinOrder(t *testing.T) {
	for _, args := range [][]string{
		{"ABCD-EFGH", "--remote", "--socks5", "1081"},
		{"--remote", "ABCD-EFGH", "--socks5=1081"},
		{"--remote", "--socks5", "1081", "ABCD-EFGH"},
	} {
		code, o, err := parseJoin(args, io.Discard)
		if err != nil || code != "ABCD-EFGH" || !o.remote || o.socks5 != 1081 {
			t.Errorf("%v: %q %+v %v", args, code, o, err)
		}
	}
	if _, _, err := parseJoin([]string{"--remote"}, io.Discard); err == nil {
		t.Error("missing code accepted")
	}
	if _, _, err := parseJoin([]string{"A", "B"}, io.Discard); err == nil {
		t.Error("two codes accepted")
	}
	_, o, _ := parseJoin([]string{"X", "--bind-device=false"}, io.Discard)
	if o.bindDevice {
		t.Error("--bind-device=false ignored")
	}
}

func TestLicensesIncludeEverything(t *testing.T) {
	var b strings.Builder
	if err := cmdLicenses(&b); err != nil {
		t.Fatal(err)
	}
	out := b.String()
	for _, want := range []string{"MIT License", "GNU LESSER GENERAL PUBLIC LICENSE", "EasyTier", "v2.6.4", "BSD", "Npcap", "tailscale.com v1", "github.com/tailscale/tailcat v0.8.0", "gvisor.dev/gvisor", "github.com/tailscale/wireguard-go", "github.com/pkg/sftp"} {
		if !strings.Contains(out, want) {
			t.Errorf("licenses output lacks %q", want)
		}
	}
}
