// Package netapi talks to the /api/net/remote routes: the HTTP client, the
// error type and the server URL check shared by remote.go.
package netapi

import (
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/dawnop/dawnop-site/client/internal/tlsroots"
)

// APIError is a non-201 answer. Detail is the server's message, already worded
// for the caller.
type APIError struct {
	Status int
	Detail string
}

func (e *APIError) Error() string {
	return fmt.Sprintf("server answered %d: %s", e.Status, e.Detail)
}

// Hint gives a short English explanation for the statuses a code can meet.
func (e *APIError) Hint() string {
	switch e.Status {
	case 404:
		return "unknown code"
	case 410:
		return "the code is expired, revoked or used up"
	case 503:
		return "remote control is not enabled on this server"
	}
	return ""
}

// NewHTTPClient builds the client used for the server calls: TLS 1.2+, system roots
// plus the built-in roots (see package tlsroots).
func NewHTTPClient() *http.Client {
	tr := http.DefaultTransport.(*http.Transport).Clone()
	tr.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: tlsroots.Pool()}
	return &http.Client{
		Transport: tr,
		Timeout:   30 * time.Second,
		// The code is in a request header. Never follow a redirect with
		// it: a misconfigured or hijacked endpoint could otherwise forward the
		// code to another host.
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return errors.New("the server answered with a redirect; refusing to follow it")
		},
	}
}

// CheckServer validates the base URL. The code travels in
// this exchange, so plain http is only accepted for loopback (local testing).
func CheckServer(raw string) (*url.URL, error) {
	u, err := url.Parse(raw)
	if err != nil || u.Host == "" {
		return nil, fmt.Errorf("invalid --server %q", raw)
	}
	switch u.Scheme {
	case "https":
	case "http":
		ip := net.ParseIP(u.Hostname())
		if u.Hostname() != "localhost" && (ip == nil || !ip.IsLoopback()) {
			return nil, errors.New("--server must use https (http is only allowed for loopback)")
		}
	default:
		return nil, fmt.Errorf("unsupported --server scheme %q", u.Scheme)
	}
	return u, nil
}

// parseAPIError turns a non-success answer into an APIError, taking the
// server's detail text when the body has one.
func parseAPIError(status int, raw []byte) *APIError {
	var e struct {
		Detail any `json:"detail"`
	}
	detail := strings.TrimSpace(string(raw))
	if json.Unmarshal(raw, &e) == nil && e.Detail != nil {
		if s, ok := e.Detail.(string); ok {
			detail = s
		} else if b, err := json.Marshal(e.Detail); err == nil {
			detail = string(b)
		}
	}
	if len(detail) > 200 {
		detail = detail[:200]
	}
	return &APIError{Status: status, Detail: detail}
}
