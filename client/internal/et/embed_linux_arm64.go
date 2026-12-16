//go:build !noembed && linux && arm64

package et

import "embed"

//go:embed bin/linux_arm64
var binFS embed.FS

const binDir = "bin/linux_arm64"
