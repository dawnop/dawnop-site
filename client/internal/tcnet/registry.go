package tcnet

import "context"

// Registry is where a tailcat address travels from the remote side to the
// operator. It is the seam for the next step: the dawnop backend keeps the
// address under an 8-character code with a short TTL, the remote side
// Publishes it and the operator Fetches it (once). Not implemented in the
// prototype: addresses are passed by hand (printed by "remote", given to
// "connect"). See client/README.md, "Tailcat prototype".
type Registry interface {
	// Publish stores addr under the code, replacing any earlier value.
	Publish(ctx context.Context, code, addr string) error
	// Fetch returns the address for code and consumes it.
	Fetch(ctx context.Context, code string) (string, error)
}
