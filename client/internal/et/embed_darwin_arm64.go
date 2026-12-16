//go:build !noembed && darwin && arm64

package et

import "embed"

//go:embed bin/darwin_arm64
var binFS embed.FS

const binDir = "bin/darwin_arm64"
