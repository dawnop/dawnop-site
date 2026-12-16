// Package state records the one running dawnnet instance so that `status` and
// `leave` (separate processes) can find it.
package state

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
)

// State is written by `join` and removed when it exits.
type State struct {
	PID        int    `json:"pid"`       // dawnnet
	CorePID    int    `json:"core_pid"`  // easytier-core
	WorkDir    string `json:"work_dir"`  // NAME of the run-N directory inside the state dir, never a path
	CLI        string `json:"cli"`       // easytier-cli path
	RPCPort    int    `json:"rpc_port"`  // easytier management port on loopback
	Socks5Port int    `json:"socks5"`    // 0 when disabled
	SSHPort    int    `json:"ssh_port"`  // 0 when --remote is off
	DeviceID   string `json:"device_id"` // as issued by the server
	Network    string `json:"network"`
	ExpiresAt  int64  `json:"expires_at"`
	Server     string `json:"server"`
	CtlPort    int    `json:"ctl_port"`   // loopback control port of the dawnnet process
	CtlSecret  string `json:"ctl_secret"` // shared secret for the control port
}

// The state directory holds the control secret and the per-run work
// directories that `leave` and stale-state cleanup delete. Anything another
// local user can plant there could turn into "delete this path" or "run this
// program" in the hands of a root-run dawnnet, so:
//
//   - it lives in a per-user location (the user's cache dir), never in a shared
//     temp dir;
//   - it is created 0700 and, every time it is opened, checked to be a real
//     directory (not a symlink), owned by the current user and not accessible
//     to group or others. A directory that fails is refused, never repaired:
//     it is someone else's;
//   - state.json stores only the NAME of the work directory, and a deletion is
//     only ever carried out on a direct child of the state directory whose name
//     dawnnet itself generated (run-<digits>).
var dir string

// Dir is the validated state directory, set by Init.
func Dir() string { return dir }

// resolve picks the directory. Order: explicit override (--state-dir or
// DAWNNET_STATE_DIR), the per-user cache directory, and finally a directory
// beside the executable. The last one is the WinPE case, where the user
// profile variables are usually missing; the same ownership and permission
// checks apply there, so a shared folder is refused rather than trusted.
func resolve(override string) (string, error) {
	if override != "" {
		return filepath.Abs(override)
	}
	if c, err := os.UserCacheDir(); err == nil && c != "" {
		return filepath.Join(c, "dawnnet"), nil
	}
	exe, err := os.Executable()
	if err != nil {
		return "", errors.New("cannot find a private place for dawnnet state; pass --state-dir")
	}
	return filepath.Join(filepath.Dir(exe), ".dawnnet-state"), nil
}

// check refuses anything but a private directory of the current user.
func check(path string) error {
	fi, err := os.Lstat(path)
	if err != nil {
		return err
	}
	if fi.Mode()&os.ModeSymlink != 0 {
		return fmt.Errorf("state directory %s is a symbolic link; refusing to use it", path)
	}
	if !fi.IsDir() {
		return fmt.Errorf("state path %s is not a directory", path)
	}
	if err := ownerAndMode(fi); err != nil {
		return fmt.Errorf("state directory %s is not private to this user (%v); refusing to use it, pass another --state-dir", path, err)
	}
	return nil
}

// Init selects and validates the state directory. With create it makes the
// directory (0700) when missing; without, a missing directory is ErrNone
// (status and leave have nothing to look at).
func Init(override string, create bool) error {
	p, err := resolve(override)
	if err != nil {
		return err
	}
	if _, err := os.Lstat(p); errors.Is(err, os.ErrNotExist) {
		if !create {
			return ErrNone
		}
		if err := os.MkdirAll(filepath.Dir(p), 0o700); err != nil {
			return err
		}
		if err := os.Mkdir(p, 0o700); err != nil && !errors.Is(err, os.ErrExist) {
			return err
		}
		// Mkdir is subject to the umask; make the mode exact. (If someone raced
		// us and made the path, check below judges what is there.)
		_ = os.Chmod(p, 0o700)
	}
	if err := check(p); err != nil {
		return err
	}
	dir = p
	return nil
}

var workName = regexp.MustCompile(`^run-[0-9]+$`)

// NewWorkDir creates a fresh run-N directory (0700) inside the state dir.
func NewWorkDir() (path, name string, err error) {
	if dir == "" {
		return "", "", errors.New("state directory not initialised")
	}
	path, err = os.MkdirTemp(dir, "run-")
	if err != nil {
		return "", "", err
	}
	return path, filepath.Base(path), nil
}

// RemoveWork deletes a work directory by name. Names that are not exactly what
// NewWorkDir produces, and paths that are not real directories directly under
// the state directory, are refused without touching anything.
func RemoveWork(name string) error {
	if dir == "" {
		return errors.New("state directory not initialised")
	}
	if !workName.MatchString(name) {
		return fmt.Errorf("refusing to remove %q: not a dawnnet work directory name", name)
	}
	p := filepath.Join(dir, name)
	fi, err := os.Lstat(p)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	if !fi.IsDir() || fi.Mode()&os.ModeSymlink != 0 {
		return fmt.Errorf("refusing to remove %s: not a plain directory", p)
	}
	return os.RemoveAll(p)
}

// Path of the state file.
func Path() string { return filepath.Join(dir, "state.json") }

// Save writes the state atomically with owner-only permissions.
func Save(s State) error {
	if dir == "" {
		return errors.New("state directory not initialised")
	}
	b, err := json.Marshal(s)
	if err != nil {
		return err
	}
	tmp := Path() + ".tmp"
	if err := os.WriteFile(tmp, b, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, Path())
}

// ErrNone means no instance is recorded.
var ErrNone = errors.New("dawnnet is not running")

// Load reads the state.
func Load() (State, error) {
	var s State
	b, err := os.ReadFile(Path())
	if errors.Is(err, os.ErrNotExist) {
		return s, ErrNone
	}
	if err != nil {
		return s, err
	}
	if err := json.Unmarshal(b, &s); err != nil {
		return s, err
	}
	return s, nil
}

// Remove deletes the state file.
func Remove() { _ = os.Remove(Path()) }
