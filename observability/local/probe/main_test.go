package main

import (
	"net"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestReady(t *testing.T) {
	for _, code := range []int{200, 204, 302, 404, 503, 0} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path != "/ready" || r.Method != "GET" {
				t.Errorf("unexpected request %v", r.URL)
				return
			}
			if code == 0 {
				select {
				case <-r.Context().Done():
				case <-time.After(4 * time.Second):
					t.Error("probe failed to time out")
				}
				return
			}
			if code == 302 {
				w.Header().Set("Location", "/")
			}
			w.WriteHeader(code)
		}))
		_, port, _ := net.SplitHostPort(server.Listener.Addr().String())
		err := ready(port)
		server.Close()
		if (err == nil) != (code >= 200 && code < 300) {
			t.Errorf("status %d, error %v", code, err)
		}
	}
	for _, port := range []string{"", "0", "65536", "123/path"} {
		if ready(port) == nil {
			t.Errorf("accepted invalid port %q", port)
		}
	}
}
