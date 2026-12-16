// Package state records the one running dawnnet instance so that `status` and
// `leave` (separate processes) can find it.
package state

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
)

// State is written by `join` and removed when it exits.
type State struct {
	PID        int    `json:"pid"`       // dawnnet
	CorePID    int    `json:"core_pid"`  // easytier-core
	WorkDir    string `json:"work_dir"`  // extracted binaries, removed on exit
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

// Dir is where the state lives: a per-user directory under the temp dir.
func Dir() string {
	return filepath.Join(os.TempDir(), "dawnnet-"+userKey())
}

func userKey() string {
	if u := os.Getenv("USER"); u != "" {
		return sanitize(u)
	}
	if u := os.Getenv("USERNAME"); u != "" {
		return sanitize(u)
	}
	return "default"
}

func sanitize(s string) string {
	b := []byte(s)
	for i, c := range b {
		switch {
		case c >= 'a' && c <= 'z', c >= 'A' && c <= 'Z', c >= '0' && c <= '9', c == '-', c == '_':
		default:
			b[i] = '_'
		}
	}
	return string(b)
}

// Path of the state file.
func Path() string { return filepath.Join(Dir(), "state.json") }

// Save writes the state atomically with owner-only permissions.
func Save(s State) error {
	if err := os.MkdirAll(Dir(), 0o700); err != nil {
		return err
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
