//go:build !noembed && darwin && amd64

package et

import "embed"

//go:embed bin/darwin_amd64
var binFS embed.FS

const binDir = "bin/darwin_amd64"
