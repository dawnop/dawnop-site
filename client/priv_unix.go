//go:build !windows

package main

import (
	"errors"
	"os"
)

// checkTunPrivilege refuses --tun early when it cannot work: creating a TUN
// device needs root.
func checkTunPrivilege() error {
	if os.Geteuid() != 0 {
		return errors.New("--tun needs root (run with sudo), or use the default SOCKS5 mode which needs no privileges")
	}
	return nil
}
