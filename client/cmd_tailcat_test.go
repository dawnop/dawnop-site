package main

import (
	"bytes"
	"flag"
	"io"
	"strings"
	"testing"

	"github.com/dawnop/dawnop-site/client/internal/joinapi"
)

func TestSplitArgsAnyOrder(t *testing.T) {
	for _, args := range [][]string{
		{"ABCD-EFGH", "--name", "pe"},
		{"--name", "pe", "ABCD-EFGH"},
		{"--name=pe", "ABCD-EFGH"},
	} {
		fs := flag.NewFlagSet("t", flag.ContinueOnError)
		fs.SetOutput(io.Discard)
		name := fs.String("name", "", "")
		pos, err := splitArgs(fs, args)
		if err != nil || pos != "ABCD-EFGH" || *name != "pe" {
			t.Errorf("%v: %q %q %v", args, pos, *name, err)
		}
	}
	fs := flag.NewFlagSet("t", flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	if _, err := splitArgs(fs, []string{"A", "B"}); err == nil {
		t.Error("two positionals accepted")
	}
}

func TestPickSession(t *testing.T) {
	one := []joinapi.Session{{Name: "a", Address: "tc1"}}
	two := []joinapi.Session{{Name: "a", Address: "tc1"}, {Name: "b", Address: "tc2"}}
	var out, errb bytes.Buffer
	pick := func(items []joinapi.Session, name, input string, tty bool) (joinapi.Session, error) {
		out.Reset()
		errb.Reset()
		return pickSession(items, name, strings.NewReader(input), tty, &out, &errb)
	}
	// Duplicate names: the most recently seen wins, and it is said so.
	dup := []joinapi.Session{{Name: "w", Address: "old", LastSeen: 5}, {Name: "w", Address: "new", LastSeen: 9}, {Name: "w", Address: "older", LastSeen: 1}}
	if s, err := pick(dup, "w", "", false); err != nil || s.Address != "new" || !strings.Contains(errb.String(), "most recently") {
		t.Errorf("duplicate names: %+v %v %q", s, err, errb.String())
	}
	// A matching --name is enough, with or without a terminal.
	if s, err := pick(one, "a", "", false); err != nil || s.Address != "tc1" {
		t.Errorf("single by name: %+v %v", s, err)
	}
	if s, err := pick(two, "b", "", false); err != nil || s.Address != "tc2" {
		t.Errorf("by name: %+v %v", s, err)
	}
	// The only session, no --name, no terminal: refused.
	if s, err := pick(one, "", "y\n", false); err == nil || s.Address != "" || !strings.Contains(err.Error(), "--name") {
		t.Errorf("non-interactive single must be refused: %+v %v", s, err)
	}
	// With a terminal: name and fingerprint shown, y required.
	hk := "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
	withKey := []joinapi.Session{{Name: "a", Address: "tc1", HostKey: hk}}
	if s, err := pick(withKey, "", "y\n", true); err != nil || s.Address != "tc1" ||
		!strings.Contains(out.String(), "SHA256:") || !strings.Contains(out.String(), "a\n") {
		t.Errorf("confirmed: %+v %v %q", s, err, out.String())
	}
	for _, in := range []string{"\n", "n\n", "", "yep\n"} {
		if s, err := pick(withKey, "", in, true); err == nil || s.Address != "" {
			t.Errorf("answer %q must not confirm: %+v %v", in, s, err)
		}
	}
	// A --name that does not match is not a way around the question.
	if _, err := pick(one, "zzz", "y\n", true); err == nil || !strings.Contains(errb.String(), `"zzz"`) {
		t.Errorf("unknown name: %v %q", err, errb.String())
	}
	if _, err := pick(two, "", "y\n", true); err == nil || !strings.Contains(errb.String(), "  a\n") || !strings.Contains(errb.String(), "  b\n") {
		t.Errorf("several without a name must list them: %v %q", err, errb.String())
	}
	if _, err := pick(nil, "", "", true); err == nil || !strings.Contains(err.Error(), "no remote is online") {
		t.Errorf("none online: %v", err)
	}
}

func TestDisplayCode(t *testing.T) {
	if got := displayCode("ABCD2345"); got != "ABCD-2345" {
		t.Error(got)
	}
}

func TestRemoteNeedsACodeOrKeys(t *testing.T) {
	var out bytes.Buffer
	if err := cmdRemote(nil, &out, &out); err == nil {
		t.Error("remote with nothing to go on started")
	}
	if err := cmdRemote([]string{"ABCD-2345", "--authorized-keys", "x"}, &out, &out); err == nil {
		t.Error("a code together with --authorized-keys was accepted")
	}
}
