package netapi

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"
)

// fakeServer answers the remote routes from a table keyed by "METHOD path" and
// records the code header of every request.
func fakeServer(t *testing.T, answers map[string]struct {
	status int
	body   string
}, codes *[]string) *httptest.Server {
	t.Helper()
	return httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if codes != nil {
			*codes = append(*codes, r.Header.Get("X-Net-Token"))
		}
		a, ok := answers[r.Method+" "+r.URL.Path]
		if !ok {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(a.status)
		_, _ = w.Write([]byte(a.body))
	}))
}

type answer = struct {
	status int
	body   string
}

func TestRemoteRoundTrip(t *testing.T) {
	var codes []string
	srv := fakeServer(t, map[string]answer{
		"GET /api/net/remote/config":     {200, `{"ssh_authorized_keys":["ssh-ed25519 AAAA k"],"derp":{"host":"derp.example","port":8443,"cert_pin":"sha256-raw:ab","stun_port":3478},"heartbeat_s":20}`},
		"POST /api/net/remote/register":  {201, `{"remote_id":"r1","ssh_authorized_keys":["ssh-ed25519 AAAA k"],"derp":{"host":"derp.example","port":8443,"cert_pin":"","stun_port":3478},"heartbeat_s":20,"expires_at":1800000000}`},
		"POST /api/net/remote/heartbeat": {200, `{"ok":true}`},
		"POST /api/net/remote/close":     {200, `{"ok":true}`},
		"GET /api/net/remote/lookup":     {200, `{"items":[{"name":"pe","address":"tcAAAA","host_key":"ssh-ed25519 AAAA h","last_seen":5}],"derp":{"host":"derp.example","port":8443,"cert_pin":"sha256-raw:ab","stun_port":3478}}`},
	}, &codes)
	defer srv.Close()
	r := &Remote{HC: srv.Client(), Server: srv.URL, Code: "ABCDEFGH"}
	ctx := context.Background()

	cfg, err := r.Config(ctx)
	if err != nil || cfg.Relay.HostPort() != "derp.example:8443" || cfg.Relay.CertPin != "sha256-raw:ab" || len(cfg.SSHAuthorizedKeys) != 1 {
		t.Fatalf("config: %+v %v", cfg, err)
	}
	reg, err := r.Register(ctx, "pe", "tcAAAA", "ssh-ed25519 AAAA h")
	if err != nil || reg.RemoteID != "r1" || reg.HeartbeatS != 20 {
		t.Fatalf("register: %+v %v", reg, err)
	}
	if err := r.Heartbeat(ctx, "r1"); err != nil {
		t.Fatal(err)
	}
	items, relay, err := r.Lookup(ctx)
	if err != nil || len(items) != 1 || items[0].Name != "pe" || items[0].Address != "tcAAAA" || items[0].HostKey != "ssh-ed25519 AAAA h" || relay.HostPort() != "derp.example:8443" || relay.CertPin != "sha256-raw:ab" || relay.STUNPort != 3478 {
		t.Fatalf("lookup: %+v %+v %v", items, relay, err)
	}
	if err := r.Close(ctx, "r1"); err != nil {
		t.Fatal(err)
	}
	for _, c := range codes {
		if c != "ABCDEFGH" {
			t.Errorf("code header %q", c)
		}
	}
	if len(codes) != 5 {
		t.Errorf("%d requests", len(codes))
	}
}

func TestRemoteErrors(t *testing.T) {
	srv := fakeServer(t, map[string]answer{
		"POST /api/net/remote/heartbeat": {410, `{"detail":"远程会话已结束"}`},
		"GET /api/net/remote/lookup":     {404, `{"detail":"加入码不存在"}`},
		"GET /api/net/remote/config":     {200, `{"ssh_authorized_keys":[],"derp":{"host":"","port":0}}`},
	}, nil)
	defer srv.Close()
	r := &Remote{HC: srv.Client(), Server: srv.URL, Code: "ABCDEFGH"}
	err := r.Heartbeat(context.Background(), "x")
	if !IsGone(err) {
		t.Errorf("410 not reported as gone: %v", err)
	}
	var ae *APIError
	if !errors.As(err, &ae) || ae.Detail != "远程会话已结束" {
		t.Errorf("detail: %v", err)
	}
	if _, _, err := r.Lookup(context.Background()); err == nil || IsGone(err) {
		t.Errorf("404: %v", err)
	}
	if _, err := r.Config(context.Background()); err == nil {
		t.Error("an empty config was accepted")
	}
}

func TestRemoteRefusesRedirect(t *testing.T) {
	var hits atomic.Int32
	other := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
	}))
	defer other.Close()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, other.URL+"/steal", http.StatusTemporaryRedirect)
	}))
	defer srv.Close()
	hc := NewHTTPClient()
	r := &Remote{HC: hc, Server: srv.URL, Code: "ABCDEFGH"}
	if _, _, err := r.Lookup(context.Background()); err == nil {
		t.Fatal("redirect followed")
	}
	if hits.Load() != 0 {
		t.Error("the code was sent to the redirect target")
	}
}

func TestKeepAliveStopsOnGone(t *testing.T) {
	var beats atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if beats.Add(1) < 3 {
			_, _ = w.Write([]byte(`{"ok":true}`))
			return
		}
		w.WriteHeader(410)
		_ = json.NewEncoder(w).Encode(map[string]string{"detail": "gone"})
	}))
	defer srv.Close()
	r := &Remote{HC: srv.Client(), Server: srv.URL, Code: "ABCDEFGH"}
	err := r.KeepAlive(context.Background(), "r1", 10*time.Millisecond, nil)
	if !IsGone(err) || beats.Load() != 3 {
		t.Errorf("err=%v beats=%d", err, beats.Load())
	}
}

func TestKeepAliveRetriesFailuresAndWarnsOnce(t *testing.T) {
	var beats atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if beats.Add(1) <= 3 {
			w.WriteHeader(502)
			return
		}
		_, _ = w.Write([]byte(`{"ok":true}`))
	}))
	defer srv.Close()
	r := &Remote{HC: srv.Client(), Server: srv.URL, Code: "ABCDEFGH"}
	ctx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
	defer cancel()
	var warns int
	if err := r.KeepAlive(ctx, "r1", 10*time.Millisecond, func(error) { warns++ }); err != nil {
		t.Fatalf("keepalive: %v", err)
	}
	if beats.Load() < 5 || warns != 1 {
		t.Errorf("beats=%d warns=%d", beats.Load(), warns)
	}
}
