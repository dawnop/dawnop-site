package joinapi

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestJoinOK(t *testing.T) {
	var gotTok, gotName, gotPath, gotQuery string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotTok = r.Header.Get("X-Net-Token")
		gotPath = r.URL.Path
		gotQuery = r.URL.RawQuery
		var b struct{ Name string }
		_ = json.NewDecoder(r.Body).Decode(&b)
		gotName = b.Name
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(201)
		_, _ = w.Write([]byte(`{"device_id":"D1","network_name":"net","credential":"c3e=","peers":["tcp://1.2.3.4:11010"],"ssh_authorized_keys":["ssh-ed25519 AAAA k"],"expires_at":1800000000}`))
	}))
	defer srv.Close()
	r, err := Join(context.Background(), srv.Client(), srv.URL, "ABCDEFGH", "laptop")
	if err != nil {
		t.Fatal(err)
	}
	if gotTok != "ABCDEFGH" || gotName != "laptop" || gotPath != "/api/net/join" || gotQuery != "" {
		t.Errorf("request: tok=%q name=%q path=%q query=%q", gotTok, gotName, gotPath, gotQuery)
	}
	if r.DeviceID != "D1" || r.NetworkName != "net" || r.Credential != "c3e=" ||
		len(r.Peers) != 1 || len(r.SSHAuthorizedKeys) != 1 || r.ExpiresAt != 1800000000 {
		t.Errorf("response: %+v", r)
	}
}

func TestJoinErrors(t *testing.T) {
	for _, tc := range []struct {
		status int
		body   string
		detail string
	}{
		{404, `{"detail":"no such code"}`, "no such code"},
		{410, `{"detail":"expired"}`, "expired"},
		{503, `{"detail":"组网功能未配置"}`, "组网功能未配置"},
		{422, `{"detail":[{"msg":"x"}]}`, `[{"msg":"x"}]`},
		{502, `bad gateway`, "bad gateway"},
	} {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.WriteHeader(tc.status)
			_, _ = w.Write([]byte(tc.body))
		}))
		_, err := Join(context.Background(), srv.Client(), srv.URL, "ABCDEFGH", "x")
		srv.Close()
		var ae *APIError
		if !errors.As(err, &ae) || ae.Status != tc.status || ae.Detail != tc.detail {
			t.Errorf("status %d: got %v", tc.status, err)
		}
	}
}

func TestJoinIncompleteResponse(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(201)
		_, _ = w.Write([]byte(`{"device_id":"D1"}`))
	}))
	defer srv.Close()
	if _, err := Join(context.Background(), srv.Client(), srv.URL, "ABCDEFGH", "x"); err == nil {
		t.Error("expected error for incomplete response")
	}
}

func TestCheckServer(t *testing.T) {
	for _, ok := range []string{"https://dawnop.com", "http://127.0.0.1:8001", "http://localhost:1", "http://[::1]:80"} {
		if _, err := CheckServer(ok); err != nil {
			t.Errorf("%s: %v", ok, err)
		}
	}
	for _, bad := range []string{"http://dawnop.com", "ftp://x", "dawnop.com", "http://10.0.0.1"} {
		if _, err := CheckServer(bad); err == nil {
			t.Errorf("%s: expected error", bad)
		}
	}
}

func TestJoinDoesNotFollowRedirects(t *testing.T) {
	var leaked string
	other := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		leaked = r.Header.Get("X-Net-Token")
		w.WriteHeader(201)
	}))
	defer other.Close()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, other.URL+"/api/net/join", http.StatusTemporaryRedirect)
	}))
	defer srv.Close()
	_, err := Join(context.Background(), NewHTTPClient(), srv.URL, "ABCDEFGH", "x")
	if err == nil || !strings.Contains(err.Error(), "redirect") {
		t.Fatalf("expected a redirect refusal, got %v", err)
	}
	if leaked != "" {
		t.Errorf("join code reached the redirect target: %q", leaked)
	}
}
