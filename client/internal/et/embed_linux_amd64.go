//go:build !noembed && linux && amd64

package et

import "embed"

//go:embed bin/linux_amd64
var binFS embed.FS

const binDir = "bin/linux_amd64"
