// Package token normalizes the 8 character join code the way the server does.
package token

import (
	"errors"
	"strings"
)

// alphabet is Crockford base32: no I, L, O, U.
const alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

// Len is the number of significant characters in a code.
const Len = 8

// maxRaw bounds what we are willing to look at, same idea as the server.
const maxRaw = 64

// ErrInvalid is returned when the input cannot be a join code.
var ErrInvalid = errors.New("invalid join code: expected 8 characters like ABCD-EFGH")

// Normalize upper-cases the input, drops dashes and spaces, reads I and L as 1
// and O as 0, and checks the result is exactly 8 alphabet characters.
func Normalize(raw string) (string, error) {
	if len(raw) > maxRaw {
		return "", ErrInvalid
	}
	var b strings.Builder
	for _, r := range strings.ToUpper(raw) {
		switch r {
		case '-', ' ':
			continue
		case 'I', 'L':
			r = '1'
		case 'O':
			r = '0'
		}
		b.WriteRune(r)
	}
	s := b.String()
	if len(s) != Len {
		return "", ErrInvalid
	}
	for _, r := range s {
		if !strings.ContainsRune(alphabet, r) {
			return "", ErrInvalid
		}
	}
	return s, nil
}
