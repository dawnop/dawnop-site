//go:build windows

package state

import "os"

// Windows has no POSIX owner or mode bits in os.FileInfo. The directory is
// created under the user's own profile (%LocalAppData%), whose default ACL
// already excludes other non-administrator users; the symlink and "is a
// directory" checks still apply. A custom --state-dir on a shared location is
// the user's responsibility on this platform.
func ownerAndMode(os.FileInfo) error { return nil }
