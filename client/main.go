// Command dawnnet gives the administrator remote control of a machine, by a
// short code.
//
//	dawnnet remote CODE [--name N] [--server URL]
//	dawnnet connect CODE [--name N] [--listen ADDR] [--server URL]
//
// It carries ssh and sftp over the Tailcat transport; the ssh server is a small
// built-in one that only the administrator's keys can use.
package main

import (
	"embed"
	"fmt"
	"io"
	"os"
)

// licenseFS carries the license texts so a copy of the binary alone is enough
// to satisfy the notices it must carry (MIT and the Go dependencies' licenses).
//
//go:embed LICENSE THIRD_PARTY
var licenseFS embed.FS

// version is set at build time with -ldflags "-X main.version=...".
var version = "dev"

const defaultServer = "https://dawnop.com"

const usage = `dawnnet ` + "%s" + `: remote control of a machine by a short code

usage:
  dawnnet licenses     print the licenses of dawnnet and everything it bundles
  dawnnet version
` + tailcatUsage

func main() {
	os.Exit(run(os.Args[1:], os.Stdout, os.Stderr))
}

func run(args []string, stdout, stderr io.Writer) int {
	if len(args) == 0 {
		fmt.Fprintf(stderr, usage, version)
		return 2
	}
	var err error
	switch args[0] {
	case "remote":
		err = cmdRemote(args[1:], stdout, stderr)
	case "connect":
		err = cmdConnect(args[1:], stdout, stderr)
	case "licenses", "--licenses":
		err = cmdLicenses(stdout)
	case "version", "--version", "-v":
		fmt.Fprintln(stdout, "dawnnet", version)
	case "help", "--help", "-h":
		fmt.Fprintf(stdout, usage, version)
	default:
		fmt.Fprintf(stderr, "unknown command %q\n\n", args[0])
		fmt.Fprintf(stderr, usage, version)
		return 2
	}
	if err != nil {
		fmt.Fprintln(stderr, "dawnnet:", err)
		return 1
	}
	return 0
}

// cmdLicenses prints dawnnet's own license, then the third-party notice, then
// every license text under THIRD_PARTY.
func cmdLicenses(w io.Writer) error {
	order := []string{"LICENSE", "THIRD_PARTY/README.md"}
	ents, err := licenseFS.ReadDir("THIRD_PARTY")
	if err != nil {
		return err
	}
	for _, e := range ents {
		if n := "THIRD_PARTY/" + e.Name(); !e.IsDir() && n != "THIRD_PARTY/README.md" {
			order = append(order, n)
		}
	}
	for _, name := range order {
		b, err := licenseFS.ReadFile(name)
		if err != nil {
			return err
		}
		fmt.Fprintf(w, "==================== %s ====================\n%s\n", name, b)
	}
	return nil
}
