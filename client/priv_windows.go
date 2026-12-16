//go:build windows

package main

import (
	"fmt"
	"os"
)

// checkTunPrivilege cannot cheaply tell an elevated token apart on Windows, so
// it only reminds the user; easytier reports the real error if it lacks rights.
func checkTunPrivilege() error {
	fmt.Fprintln(os.Stderr, "note: --tun needs an administrator console and wintun.dll")
	return nil
}
