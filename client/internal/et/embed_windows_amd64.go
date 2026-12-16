//go:build !noembed && windows && amd64

package et

import "embed"

//go:embed bin/windows_amd64
var binFS embed.FS

const binDir = "bin/windows_amd64"
