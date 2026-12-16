//go:build !linux && !windows

package et

import "syscall"

func extraAttr(*syscall.SysProcAttr) {}
