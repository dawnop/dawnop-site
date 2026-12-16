package et

import (
	"os/exec"
	"strings"
	"testing"
)

func TestParseNode(t *testing.T) {
	ip, ver, err := ParseNode([]byte(`{"ipv4_addr":"10.126.126.2/24","version":"2.6.4-x"}`))
	if err != nil || ip != "10.126.126.2" || ver != "2.6.4-x" {
		t.Errorf("got %q %q %v", ip, ver, err)
	}
	ip, _, err = ParseNode([]byte(`{"ipv4_addr":""}`))
	if err != nil || ip != "" {
		t.Errorf("empty: %q %v", ip, err)
	}
	if _, _, err := ParseNode([]byte(`nope`)); err == nil {
		t.Error("expected error")
	}
}

func TestParsePeers(t *testing.T) {
	n, err := ParsePeers([]byte(`[{"cost":"Local"},{"cost":"p2p"},{"cost":"relay(2)"}]`))
	if err != nil || n != 2 {
		t.Errorf("got %d %v", n, err)
	}
}

// With the real bundle present (after scripts/fetch-easytier.sh), the
// extracted core must at least run.
func TestExtractRuns(t *testing.T) {
	if !Embedded() {
		t.Skip("no bundled EasyTier in this build")
	}
	dir := t.TempDir()
	core, cli, err := Extract(dir)
	if err != nil {
		t.Fatal(err)
	}
	for _, p := range []string{core, cli} {
		out, err := exec.Command(p, "--version").CombinedOutput()
		if err != nil || !strings.Contains(string(out), "2.6.4") {
			t.Errorf("%s --version: %q %v", p, out, err)
		}
	}
}
