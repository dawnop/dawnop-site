//go:build !windows

package sshd

import (
	"context"
	"os/exec"
)

// shellCommand runs the line through /bin/sh -c, like OpenSSH does for exec
// requests when the login shell is a POSIX shell.
func shellCommand(ctx context.Context, line string) *exec.Cmd {
	return exec.CommandContext(ctx, "/bin/sh", "-c", line)
}
