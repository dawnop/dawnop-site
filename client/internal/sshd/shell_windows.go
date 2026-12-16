//go:build windows

package sshd

import (
	"context"
	"os/exec"
	"syscall"
)

// shellCommand runs the line through cmd.exe /c. The command line is passed
// verbatim (CmdLine) because cmd.exe does not follow the argv quoting rules
// Go would otherwise apply.
func shellCommand(ctx context.Context, line string) *exec.Cmd {
	cmd := exec.CommandContext(ctx, "cmd.exe")
	cmd.SysProcAttr = &syscall.SysProcAttr{CmdLine: "cmd.exe /c " + line, HideWindow: true}
	return cmd
}
