// Package tlsroots supplies the certificate pool used to talk to the dawnop
// server.
//
// Design: the pool is the union of the system roots and a small built-in set
// (the ISRG roots that Let's Encrypt chains end in, see scripts/fetch-roots.sh).
// The target environments include WinPE and minimal containers, where the
// system store is often empty or stale, so the built-in roots are the ones that
// make HTTPS work there. The system roots stay in the union so that a site
// moving to another CA does not strand clients that have a working store. This
// is deliberately not pinning: it widens trust to the system store, it never
// narrows it.
package tlsroots

import (
	"crypto/x509"
	_ "embed"
)

//go:embed roots.pem
var rootsPEM []byte

// Pool returns system roots plus the built-in roots.
func Pool() *x509.CertPool {
	pool, err := x509.SystemCertPool()
	if err != nil || pool == nil {
		pool = x509.NewCertPool()
	}
	pool.AppendCertsFromPEM(rootsPEM)
	return pool
}

// BuiltinOnly returns a pool with only the built-in roots (used by tests).
func BuiltinOnly() *x509.CertPool {
	pool := x509.NewCertPool()
	pool.AppendCertsFromPEM(rootsPEM)
	return pool
}
