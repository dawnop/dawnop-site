package tcnet

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/tailscale/tailcat"
)

// A relay whose certificate the client does not accept (no pin, not marked
// insecure) must stop Start with a clear error instead of handing out an
// address nobody can reach.
func TestStartFailsWhenRelayTLSIsUntrusted(t *testing.T) {
	d := localDERP(t)
	d.insecure = false
	old := probeWait
	probeWait = 4 * time.Second
	t.Cleanup(func() { probeWait = old })
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	r, err := Start(ctx, d, nil, nil)
	if err == nil {
		r.Close()
		t.Fatal("Start succeeded against a relay it cannot trust")
	}
	if !strings.Contains(err.Error(), "relay") {
		t.Fatalf("unhelpful error: %v", err)
	}
}

func TestCheckAddrRelay(t *testing.T) {
	site := DERP{HostPort: "derp.example:8443", CertPin: "sha256-raw:ab", STUNPort: 3478}
	mk := func(d DERP) tailcat.Addr {
		region, err := d.Region()
		if err != nil {
			t.Fatal(err)
		}
		s := &tailcat.Server{Region: region}
		s.Logf = func(string, ...any) {}
		ln, err := s.Listen(context.Background(), "tcp", ":22")
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { ln.Close(); BoundedClose(s) })
		return s.TailcatAddr()
	}
	if err := CheckAddrRelay(mk(site), site); err != nil {
		t.Fatalf("the site's own relay was refused: %v", err)
	}
	for name, d := range map[string]DERP{
		"other host": {HostPort: "evil.example:8443", CertPin: "sha256-raw:ab"},
		"other port": {HostPort: "derp.example:9443", CertPin: "sha256-raw:ab"},
		"other pin":  {HostPort: "derp.example:8443", CertPin: "sha256-raw:cd"},
		"no pin":     {HostPort: "derp.example:8443"},
		"insecure":   {HostPort: "derp.example:8443", CertPin: "sha256-raw:ab", insecure: true},
	} {
		if err := CheckAddrRelay(mk(d), site); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}
