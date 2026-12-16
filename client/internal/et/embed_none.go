//go:build noembed || !((linux && (amd64 || arm64)) || (darwin && (amd64 || arm64)) || (windows && amd64))

package et

import "embed"

// No EasyTier is bundled in this build (the noembed tag, or a platform we do
// not ship); the caller must pass --easytier-bin.
var binFS embed.FS

const binDir = ""
