//go:build linux

package et

import "syscall"

// If dawnnet is killed outright, the kernel takes easytier-core down with it.
func extraAttr(a *syscall.SysProcAttr) { a.Pdeathsig = syscall.SIGKILL }
