package tcnet

import (
	"net/http"
	"reflect"
	"testing"

	"tailscale.com/feature"
	"tailscale.com/net/netcheck"
	"tailscale.com/net/portmapper/portmappertype"
	"tailscale.com/net/tshttpproxy"
)

// These tests pin what keeps dawnnet from talking to anyone but the site and
// its peer (see egress.go and the audit in the PR that added it). A tailscale
// upgrade that links one of these features in turns them red.

func TestNoOSProxyDiscovery(t *testing.T) {
	f, ok := feature.HookProxyFromEnvironment.GetOk()
	if !ok {
		t.Fatal("proxy hook unset: env proxies (HTTPS_PROXY) would stop working")
	}
	got := reflect.ValueOf(f).Pointer()
	if got == reflect.ValueOf(tshttpproxy.ProxyFromEnvironment).Pointer() {
		t.Fatal("proxy hook is tailscale's, which asks WinHTTP (WPAD) on Windows")
	}
	if got != reflect.ValueOf(http.ProxyFromEnvironment).Pointer() {
		t.Fatal("proxy hook is not http.ProxyFromEnvironment")
	}
}

func TestNoPortMapperOrCaptivePortal(t *testing.T) {
	if portmappertype.HookNewPortMapper.IsSet() {
		t.Error("portmapper linked in: UPnP SSDP and NAT-PMP/PCP probes to the gateway")
	}
	if netcheck.HookStartCaptivePortalDetection.IsSet() {
		t.Error("captive portal detection linked in: HTTP probes to Tailscale hosts")
	}
}
