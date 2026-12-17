package tcnet

import (
	"testing"
	"time"
)

func TestRelayWatch(t *testing.T) {
	relayed := []Path{{Peer: "a", Relay: "dawn"}}
	direct := []Path{{Peer: "a", Endpoint: "1.2.3.4:5"}}
	t0 := time.Unix(1000, 0)
	var w relayWatch
	if w.observe(t0, relayed) || w.observe(t0.Add(9*time.Second), relayed) {
		t.Fatal("hint before the delay")
	}
	if !w.observe(t0.Add(10*time.Second), relayed) {
		t.Fatal("no hint after the delay")
	}
	if w.observe(t0.Add(30*time.Second), relayed) {
		t.Fatal("hint repeated")
	}
	if w.observe(t0.Add(31*time.Second), direct) {
		t.Fatal("hint on a direct path")
	}
	if w.observe(t0.Add(32*time.Second), relayed) || !w.observe(t0.Add(42*time.Second), relayed) {
		t.Fatal("a direct path should restart the clock")
	}
	var mixed relayWatch
	if mixed.observe(t0, append(relayed, direct...)) || mixed.observe(t0.Add(20*time.Second), append(relayed, direct...)) {
		t.Fatal("hint although one route is direct")
	}
}
