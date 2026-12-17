package tcnet

import (
	"context"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/tailscale/tailcat"
)

// Path says how traffic currently reaches the other end. It comes from
// tailscale's own status structures (magicsock), not from log text.
type Path struct {
	Peer     string // short node key of the other end, for the remote side's list
	Endpoint string // ip:port of the direct UDP path; empty when relayed
	Relay    string // DERP region code when relayed
	RTT      time.Duration
}

// Direct reports whether packets flow peer to peer rather than through DERP.
func (p Path) Direct() bool { return p.Endpoint != "" }

// Sig identifies the route without the round trip time, which changes on
// every probe; a changed Sig is a path change.
func (p Path) Sig() string {
	if p.Direct() {
		return p.Peer + " direct " + p.Endpoint
	}
	return p.Peer + " DERP " + p.Relay
}

func (p Path) String() string {
	s := "via DERP " + p.Relay
	if p.Direct() {
		s = "direct " + p.Endpoint
	}
	if p.Peer != "" {
		s = p.Peer + ": " + s
	}
	if p.RTT > 0 {
		s += fmt.Sprintf(", rtt %.1f ms", float64(p.RTT)/float64(time.Millisecond))
	}
	return s
}

// ClientPath probes the server with a disco ping. The reply says whether it
// came back over a direct path or through which relay, and how long it took.
// Probing repeatedly also drives tailscale's direct path discovery.
func ClientPath(ctx context.Context, c *tailcat.Client) (Path, error) {
	res, err := c.DiscoPing(ctx)
	if err != nil {
		return Path{}, err
	}
	return Path{
		Endpoint: res.Endpoint,
		Relay:    res.DERPRegionCode,
		RTT:      time.Duration(res.LatencySeconds * float64(time.Second)),
	}, nil
}

// Paths lists the clients known to this remote (a client is added to it after
// its first meow handshake)
// and the route each one uses. The server side has no ping API, so there is
// no round trip time here.
func (r *Remote) Paths() []Path {
	st := r.srv.Status()
	var out []Path
	for k, ps := range st.Peer {
		out = append(out, Path{Peer: k.ShortString(), Endpoint: ps.CurAddr, Relay: ps.Relay})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Peer < out[j].Peer })
	return out
}

// RelayHintAfter is how long every route must stay relayed before the hint.
const RelayHintAfter = 10 * time.Second

// RelayHint is the one line printed when no direct path comes up.
const RelayHint = "relay (direct connection not established; likely symmetric NAT on one side; throughput limited by relay)"

// relayWatch decides when to print RelayHint: once per stretch in which every
// route has been relayed for RelayHintAfter. A direct path resets it.
type relayWatch struct {
	since time.Time
	shown bool
}

// observe reports whether the hint is due at now, given the current routes.
func (w *relayWatch) observe(now time.Time, ps []Path) bool {
	for _, p := range ps {
		if p.Direct() {
			*w = relayWatch{}
			return false
		}
	}
	if w.since.IsZero() {
		w.since = now
	}
	if w.shown || now.Sub(w.since) < RelayHintAfter {
		return false
	}
	w.shown = true
	return true
}

// Watch calls probe every interval and passes emit a line whenever the set of
// routes changes, and also every refresh (so the round trip time stays
// current). It returns when ctx ends. probe errors are skipped.
func Watch(ctx context.Context, interval, refresh time.Duration, probe func(context.Context) ([]Path, error), emit func(string)) {
	var last string
	var lastEmit time.Time
	var rw relayWatch
	tick := func() {
		pctx, cancel := context.WithTimeout(ctx, interval)
		defer cancel()
		ps, err := probe(pctx)
		if err != nil || len(ps) == 0 {
			return
		}
		if rw.observe(time.Now(), ps) {
			defer emit(RelayHint)
		}
		var sig, line []string
		for _, p := range ps {
			sig = append(sig, p.Sig())
			line = append(line, p.String())
		}
		s := strings.Join(sig, ";")
		if s == last && time.Since(lastEmit) < refresh {
			return
		}
		last, lastEmit = s, time.Now()
		emit(strings.Join(line, "; "))
	}
	tick()
	t := time.NewTicker(interval)
	defer t.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-t.C:
			tick()
		}
	}
}

// BoundedClose closes c but gives up waiting after closeGrace. tailcat's
// Close can stall with live sessions; the process is about to exit anyway.
func BoundedClose(c interface{ Close() error }) {
	boundedWait(func() { _ = c.Close() }, closeGrace)
}
