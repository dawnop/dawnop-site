package netapi

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestParseAPIError(t *testing.T) {
	for _, tc := range []struct {
		status int
		body   string
		detail string
	}{
		{404, `{"detail":"no such code"}`, "no such code"},
		{410, `{"detail":"expired"}`, "expired"},
		{503, `{"detail":"远程控制功能未配置"}`, "远程控制功能未配置"},
		{422, `{"detail":[{"msg":"x"}]}`, `[{"msg":"x"}]`},
		{502, `bad gateway`, "bad gateway"},
	} {
		ae := parseAPIError(tc.status, []byte(tc.body))
		if ae.Status != tc.status || ae.Detail != tc.detail {
			t.Errorf("status %d: got %+v", tc.status, ae)
		}
	}
	if h := (&APIError{Status: 410}).Hint(); h == "" {
		t.Error("410 has no hint")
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

func TestClientDoesNotFollowRedirects(t *testing.T) {
	var leaked string
	other := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		leaked = r.Header.Get("X-Net-Token")
		w.WriteHeader(201)
	}))
	defer other.Close()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, other.URL+"/api/net/remote/lookup", http.StatusTemporaryRedirect)
	}))
	defer srv.Close()
	req, err := http.NewRequestWithContext(context.Background(), http.MethodGet, srv.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("X-Net-Token", "ABCDEFGH")
	_, err = NewHTTPClient().Do(req)
	if err == nil || !strings.Contains(err.Error(), "redirect") {
		t.Fatalf("expected a redirect refusal, got %v", err)
	}
	if leaked != "" {
		t.Errorf("code reached the redirect target: %q", leaked)
	}
}
