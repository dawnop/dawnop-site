//go:build !windows

package et

import (
	"os"
	"os/exec"
	"syscall"
)

func setProcAttr(cmd *exec.Cmd) {
	// Own process group: a terminal Ctrl-C reaches dawnnet only, which then
	// stops easytier in an orderly way.
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	extraAttr(cmd.SysProcAttr)
}

func interrupt(p *os.Process) { _ = p.Signal(syscall.SIGTERM) }
