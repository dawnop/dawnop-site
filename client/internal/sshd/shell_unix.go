//go:build !windows

package sshd

import (
	"context"
	"os/exec"
	"syscall"
)

// shellCommand runs the line through /bin/sh -c, like OpenSSH does for exec
// requests when the login shell is a POSIX shell. The shell gets its own
// process group and cancelling kills the whole group: killing only the shell
// leaves grandchildren (sh -c "sleep 30") running, holding the output pipe
// open, so ending a session would otherwise wait out the WaitDelay and then
// orphan them.
func shellCommand(ctx context.Context, line string) *exec.Cmd {
	cmd := exec.CommandContext(ctx, "/bin/sh", "-c", line)
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Cancel = func() error { return syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL) }
	return cmd
}
