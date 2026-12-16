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
	var out bytes.Buffer
	if s, err := pickSession(one, "", &out); err != nil || s.Address != "tc1" {
		t.Errorf("single: %+v %v", s, err)
	}
	if s, err := pickSession(two, "b", &out); err != nil || s.Address != "tc2" {
		t.Errorf("by name: %+v %v", s, err)
	}
	out.Reset()
	if _, err := pickSession(two, "", &out); err == nil || !strings.Contains(out.String(), "  a\n") || !strings.Contains(out.String(), "  b\n") {
		t.Errorf("several without a name must list them: %v %q", err, out.String())
	}
	out.Reset()
	if _, err := pickSession(two, "zzz", &out); err == nil || !strings.Contains(out.String(), `"zzz"`) {
		t.Errorf("unknown name: %v %q", err, out.String())
	}
	if _, err := pickSession(nil, "", &out); err == nil || !strings.Contains(err.Error(), "no remote is online") {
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
