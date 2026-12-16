//go:build !windows

package state

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func reset(t *testing.T) {
	t.Helper()
	old, oldUID := dir, uidFunc
	t.Cleanup(func() { dir, uidFunc = old, oldUID })
	dir = ""
}

func TestInitCreatesPrivateDir(t *testing.T) {
	reset(t)
	p := filepath.Join(t.TempDir(), "a", "state")
	if err := Init(p, true); err != nil {
		t.Fatal(err)
	}
	fi, err := os.Stat(p)
	if err != nil || fi.Mode().Perm() != 0o700 {
		t.Fatalf("mode %v err %v", fi.Mode(), err)
	}
	// Reopening an existing private directory works, and without create a
	// missing one is just "not running".
	if err := Init(p, false); err != nil {
		t.Fatal(err)
	}
	if err := Init(filepath.Join(t.TempDir(), "none"), false); err != ErrNone {
		t.Fatalf("missing dir: %v", err)
	}
}

func TestInitRefusesWideMode(t *testing.T) {
	reset(t)
	p := filepath.Join(t.TempDir(), "state")
	if err := os.Mkdir(p, 0o700); err != nil {
		t.Fatal(err)
	}
	for _, mode := range []os.FileMode{0o777, 0o770, 0o707, 0o755} {
		if err := os.Chmod(p, mode); err != nil {
			t.Fatal(err)
		}
		if err := Init(p, true); err == nil {
			t.Errorf("mode %o accepted", mode)
		}
	}
	// And it was not "repaired".
	if fi, _ := os.Stat(p); fi.Mode().Perm() != 0o755 {
		t.Errorf("directory was modified: %v", fi.Mode())
	}
}

func TestInitRefusesOtherOwner(t *testing.T) {
	reset(t)
	p := filepath.Join(t.TempDir(), "state")
	if err := os.Mkdir(p, 0o700); err != nil {
		t.Fatal(err)
	}
	uidFunc = func() int { return os.Geteuid() + 1 } // pretend we are someone else
	if err := Init(p, true); err == nil || !strings.Contains(err.Error(), "owned by") {
		t.Fatalf("other owner accepted: %v", err)
	}
}

func TestInitRefusesSymlink(t *testing.T) {
	reset(t)
	base := t.TempDir()
	real := filepath.Join(base, "real")
	if err := os.Mkdir(real, 0o700); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(base, "link")
	if err := os.Symlink(real, link); err != nil {
		t.Fatal(err)
	}
	if err := Init(link, true); err == nil || !strings.Contains(err.Error(), "symbolic link") {
		t.Fatalf("symlink accepted: %v", err)
	}
}

func TestRemoveWorkNeverLeavesTheStateDir(t *testing.T) {
	reset(t)
	base := t.TempDir()
	victim := filepath.Join(base, "victim")
	if err := os.MkdirAll(filepath.Join(victim, "keep"), 0o700); err != nil {
		t.Fatal(err)
	}
	p := filepath.Join(base, "state")
	if err := Init(p, true); err != nil {
		t.Fatal(err)
	}
	// A planted state.json that points outside, in every shape.
	for _, name := range []string{victim, "../victim", "run-1/../../victim", "", ".", "run-x", "victim", "run-1/x"} {
		_ = RemoveWork(name)
		if _, err := os.Stat(filepath.Join(victim, "keep")); err != nil {
			t.Fatalf("RemoveWork(%q) deleted outside the state dir", name)
		}
	}
	for _, name := range []string{victim, "../victim", "run-x", "run-1/x", ".."} {
		if err := RemoveWork(name); err == nil {
			t.Errorf("RemoveWork(%q) accepted", name)
		}
	}
	// A run-N symlink pointing outside is refused, target intact.
	if err := os.Symlink(victim, filepath.Join(p, "run-7")); err != nil {
		t.Fatal(err)
	}
	if err := RemoveWork("run-7"); err == nil {
		t.Error("symlinked work dir accepted")
	}
	if _, err := os.Stat(filepath.Join(victim, "keep")); err != nil {
		t.Fatal("symlink target deleted")
	}
	// The legitimate case still works.
	w, name, err := NewWorkDir()
	if err != nil {
		t.Fatal(err)
	}
	if err := RemoveWork(name); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(w); !os.IsNotExist(err) {
		t.Error("work dir not removed")
	}
}

func TestPlantedStateJSONDoesNotDelete(t *testing.T) {
	reset(t)
	base := t.TempDir()
	victim := filepath.Join(base, "victim")
	if err := os.MkdirAll(victim, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := Init(filepath.Join(base, "state"), true); err != nil {
		t.Fatal(err)
	}
	if err := Save(State{WorkDir: victim}); err != nil {
		t.Fatal(err)
	}
	st, err := Load()
	if err != nil {
		t.Fatal(err)
	}
	if err := RemoveWork(st.WorkDir); err == nil {
		t.Error("absolute path from state.json accepted")
	}
	if _, err := os.Stat(victim); err != nil {
		t.Fatal("victim deleted")
	}
}
