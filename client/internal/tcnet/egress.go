package tcnet

import (
	"net/http"
	"net/url"

	"tailscale.com/feature"
)

// dawnnet must only talk to the site and its peer. Tailscale's own proxy
// lookup (feature/useproxy, linked in by tailcat) also asks the operating
// system: on Windows that is WinHttpGetProxyForUrl with WPAD auto-detection,
// i.e. a DHCP INFORM broadcast and DNS queries for wpad.<suffix>, and possibly
// a PAC download from a LAN host. Endpoint security products flag exactly that.
//
// Keep proxy support, but only from the environment (HTTPS_PROXY, NO_PROXY),
// the same as the rest of dawnnet's HTTPS. The hook can only be set once and
// feature/useproxy sets it during its init, so replace the whole value here;
// this package's init runs after every one of its dependencies'.
func init() {
	feature.HookProxyFromEnvironment = feature.Hook[func(*http.Request) (*url.URL, error)]{}
	feature.HookProxyFromEnvironment.Set(http.ProxyFromEnvironment)
}
