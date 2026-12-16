// Package joinapi talks to POST /api/net/join.
package joinapi

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/dawnop/dawnop-site/client/internal/tlsroots"
)

// Response is the body of a successful join (HTTP 201).
type Response struct {
	DeviceID          string   `json:"device_id"`
	NetworkName       string   `json:"network_name"`
	Credential        string   `json:"credential"`
	Peers             []string `json:"peers"`
	SSHAuthorizedKeys []string `json:"ssh_authorized_keys"`
	ExpiresAt         int64    `json:"expires_at"` // unix seconds
}

// APIError is a non-201 answer. Detail is the server's message, already worded
// for the joiner.
type APIError struct {
	Status int
	Detail string
}

func (e *APIError) Error() string {
	return fmt.Sprintf("server answered %d: %s", e.Status, e.Detail)
}

// Hint gives a short English explanation for the statuses join can return.
func (e *APIError) Hint() string {
	switch e.Status {
	case 404:
		return "unknown join code"
	case 410:
		return "the join code is expired, revoked or used up"
	case 503:
		return "networking is not enabled on this server"
	}
	return ""
}

// NewHTTPClient builds the client used for joining: TLS 1.2+, system roots
// plus the built-in roots (see package tlsroots).
func NewHTTPClient() *http.Client {
	tr := http.DefaultTransport.(*http.Transport).Clone()
	tr.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: tlsroots.Pool()}
	return &http.Client{
		Transport: tr,
		Timeout:   30 * time.Second,
		// The join code is in a request header. Never follow a redirect with
		// it: a misconfigured or hijacked endpoint could otherwise forward the
		// code to another host.
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return errors.New("the join service answered with a redirect; refusing to follow it")
		},
	}
}

// CheckServer validates the base URL. The code and the credential travel in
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

// Join trades a normalized code for a device credential.
func Join(ctx context.Context, hc *http.Client, server, code, name string) (*Response, error) {
	u, err := CheckServer(server)
	if err != nil {
		return nil, err
	}
	body, err := json.Marshal(map[string]string{"name": name})
	if err != nil {
		return nil, err
	}
	endpoint := strings.TrimRight(u.String(), "/") + "/api/net/join"
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Net-Token", code)
	resp, err := hc.Do(req)
	if err != nil {
		return nil, fmt.Errorf("contact %s: %w", u.Host, err)
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusCreated && resp.StatusCode != http.StatusOK {
		return nil, parseAPIError(resp.StatusCode, raw)
	}
	var out Response
	if err := json.Unmarshal(raw, &out); err != nil {
		return nil, fmt.Errorf("decode join response: %w", err)
	}
	if out.NetworkName == "" || out.Credential == "" || len(out.Peers) == 0 {
		return nil, errors.New("join response is missing network_name, credential or peers")
	}
	return &out, nil
}
