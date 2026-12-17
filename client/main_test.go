package main

import (
	"strings"
	"testing"
)

func TestLicensesIncludeEverything(t *testing.T) {
	var b strings.Builder
	if err := cmdLicenses(&b); err != nil {
		t.Fatal(err)
	}
	out := b.String()
	for _, want := range []string{"MIT License", "BSD", "tailscale.com v1", "github.com/tailscale/tailcat v0.8.0", "gvisor.dev/gvisor", "github.com/tailscale/wireguard-go", "github.com/pkg/sftp"} {
		if !strings.Contains(out, want) {
			t.Errorf("licenses output lacks %q", want)
		}
	}
	for _, gone := range []string{"EasyTier", "Npcap"} {
		if strings.Contains(out, gone) {
			t.Errorf("licenses output still mentions %q", gone)
		}
	}
}
