//go:build windows

package et

import (
	"os"
	"os/exec"
	"syscall"
)

func setProcAttr(cmd *exec.Cmd) {
	// No console window for the child.
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
}

// Windows has no SIGTERM; Stop falls back to Kill after the grace period, which
// is immediate here because Process.Signal(Interrupt) is not supported.
func interrupt(p *os.Process) { _ = p.Kill() }
