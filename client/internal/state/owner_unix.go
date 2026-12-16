//go:build !windows

package state

import (
	"errors"
	"fmt"
	"os"
	"syscall"
)

// uidFunc is replaceable in tests.
var uidFunc = os.Geteuid

func ownerAndMode(fi os.FileInfo) error {
	st, ok := fi.Sys().(*syscall.Stat_t)
	if !ok {
		return errors.New("cannot read the owner")
	}
	if int(st.Uid) != uidFunc() {
		return fmt.Errorf("owned by uid %d", st.Uid)
	}
	if fi.Mode().Perm()&0o077 != 0 {
		return fmt.Errorf("mode %o is wider than 0700", fi.Mode().Perm())
	}
	return nil
}
