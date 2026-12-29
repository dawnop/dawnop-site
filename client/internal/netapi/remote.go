package netapi

// The remote-session half of the net API: a machine publishes the Tailcat
// address it listens on under a code, keeps it alive with heartbeats, and
// the operator looks it up by the same code. See POST /api/net/remote/*.

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

// Relay is the DERP relay the server wants remotes and operators to use.
type Relay struct {
	Host     string `json:"host"`
	Port     int    `json:"port"`
	CertPin  string `json:"cert_pin"`
	STUNPort int    `json:"stun_port"`
}

// HostPort is "host:port" for tcnet.DERP.
func (r Relay) HostPort() string { return fmt.Sprintf("%s:%d", r.Host, r.Port) }

// RemoteConfig is what a remote needs before it can make its address.
type RemoteConfig struct {
	SSHAuthorizedKeys []string `json:"ssh_authorized_keys"`
	Relay             Relay    `json:"derp"`
	HeartbeatS        int      `json:"heartbeat_s"`
}

// Registered is the answer to publishing an address.
type Registered struct {
	RemoteID          string   `json:"remote_id"`
	SSHAuthorizedKeys []string `json:"ssh_authorized_keys"`
	Relay             Relay    `json:"derp"`
	HeartbeatS        int      `json:"heartbeat_s"`
	ExpiresAt         int64    `json:"expires_at"`
}

// Session is one live remote found by a lookup.
type Session struct {
	Name     string `json:"name"`
	Address  string `json:"address"`
	HostKey  string `json:"host_key"`
	LastSeen int64  `json:"last_seen"`
}

// Remote talks to the remote-session routes of one server with one code.
type Remote struct {
	HC     *http.Client
	Server string
	Code   string
}

// call sends one request with the code header and decodes a 2xx answer into
// out (when non-nil). Any other status is an *APIError.
func (r *Remote) call(ctx context.Context, method, path string, in, out any) error {
	u, err := CheckServer(r.Server)
	if err != nil {
		return err
	}
	var body io.Reader
	if in != nil {
		b, err := json.Marshal(in)
		if err != nil {
			return err
		}
		body = bytes.NewReader(b)
	}
	req, err := http.NewRequestWithContext(ctx, method, strings.TrimRight(u.String(), "/")+path, body)
	if err != nil {
		return err
	}
	if in != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	req.Header.Set("X-Net-Token", r.Code)
	resp, err := r.HC.Do(req)
	if err != nil {
		return fmt.Errorf("contact %s: %w", u.Host, err)
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return err
	}
	if resp.StatusCode < 200 || resp.StatusCode > 299 {
		return parseAPIError(resp.StatusCode, raw)
	}
	if out == nil {
		return nil
	}
	if err := json.Unmarshal(raw, out); err != nil {
		return fmt.Errorf("decode %s: %w", path, err)
	}
	return nil
}

// Config asks for the ssh keys and relay a remote must use. Spends nothing.
func (r *Remote) Config(ctx context.Context) (*RemoteConfig, error) {
	var out RemoteConfig
	if err := r.call(ctx, http.MethodGet, "/api/net/remote/config", nil, &out); err != nil {
		return nil, err
	}
	if out.Relay.Host == "" || out.Relay.Port == 0 || len(out.SSHAuthorizedKeys) == 0 {
		return nil, errors.New("remote config is missing the relay or the ssh keys")
	}
	return &out, nil
}

// Register publishes the address together with the ssh host key the remote
// serves (an authorized_keys style line), so the operator can pin it. This
// spends one use of the code.
func (r *Remote) Register(ctx context.Context, name, address, hostKey string) (*Registered, error) {
	var out Registered
	err := r.call(ctx, http.MethodPost, "/api/net/remote/register", map[string]string{"name": name, "address": address, "host_key": hostKey}, &out)
	if err != nil {
		return nil, err
	}
	if out.RemoteID == "" {
		return nil, errors.New("register response has no remote_id")
	}
	return &out, nil
}

// Heartbeat says the session is still there. A 410 (see IsGone) means the
// server ended it: stop.
func (r *Remote) Heartbeat(ctx context.Context, remoteID string) error {
	return r.call(ctx, http.MethodPost, "/api/net/remote/heartbeat", map[string]string{"remote_id": remoteID}, nil)
}

// Close tells the server the remote is leaving.
func (r *Remote) Close(ctx context.Context, remoteID string) error {
	return r.call(ctx, http.MethodPost, "/api/net/remote/close", map[string]string{"remote_id": remoteID}, nil)
}

// Lookup returns the live sessions under the code together with the site's
// relay config (when provided by the server). Spends nothing.
func (r *Remote) Lookup(ctx context.Context) ([]Session, Relay, error) {
	var out struct {
		Items []Session `json:"items"`
		Relay Relay     `json:"derp"`
	}
	if err := r.call(ctx, http.MethodGet, "/api/net/remote/lookup", nil, &out); err != nil {
		return nil, Relay{}, err
	}
	return out.Items, out.Relay, nil
}

// IsGone reports whether err is the server saying the code or session no
// longer exists (HTTP 410).
func IsGone(err error) bool {
	var ae *APIError
	return errors.As(err, &ae) && ae.Status == http.StatusGone
}

// KeepAlive sends a heartbeat every period until ctx ends. It returns nil when
// ctx ends and an error when the server says the session is gone (410) or
// refuses the code (404); network errors and 5xx answers are retried. onWarn,
// if set, hears each failed beat once per run of failures.
func (r *Remote) KeepAlive(ctx context.Context, remoteID string, period time.Duration, onWarn func(error)) error {
	t := time.NewTicker(period)
	defer t.Stop()
	failing := false
	for {
		select {
		case <-ctx.Done():
			return nil
		case <-t.C:
		}
		hctx, cancel := context.WithTimeout(ctx, 15*time.Second)
		err := r.Heartbeat(hctx, remoteID)
		cancel()
		if ctx.Err() != nil {
			return nil
		}
		var ae *APIError
		switch {
		case err == nil:
			failing = false
		case errors.As(err, &ae) && (ae.Status == http.StatusGone || ae.Status == http.StatusNotFound):
			return err
		default:
			if !failing && onWarn != nil {
				onWarn(err)
			}
			failing = true
		}
	}
}
