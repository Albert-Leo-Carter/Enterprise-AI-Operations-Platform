package security

import (
	"context"
	"errors"
	"net"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

type stubResolver struct {
	records map[string][]net.IPAddr
}

func (s stubResolver) LookupIPAddr(_ context.Context, host string) ([]net.IPAddr, error) {
	if addrs, ok := s.records[host]; ok {
		return addrs, nil
	}
	return nil, errors.New("nxdomain")
}

func TestSSRFGuardBlocksUnsafeTargets(t *testing.T) {
	guard := &SSRFGuard{
		Resolver: stubResolver{
			records: map[string][]net.IPAddr{
				"public.example.com": {{IP: net.ParseIP("93.184.216.34")}},
				"rebind.evil.com":    {{IP: net.ParseIP("169.254.169.254")}},
				"ipv6map.evil.com":   {{IP: net.ParseIP("::ffff:127.0.0.1")}},
				"private.evil.com":   {{IP: net.ParseIP("10.20.30.40")}},
			},
		},
	}

	blocked := []string{
		"http://127.0.0.1:8080/admin",
		"http://[::1]/secret",
		"http://[::ffff:127.0.0.1]/secret",
		"http://[::ffff:169.254.169.254]/latest/meta-data/",
		"http://169.254.169.254/latest/meta-data/",
		"http://10.0.0.5/internal",
		"http://172.16.0.1/internal",
		"http://192.168.1.10/internal",
		"http://100.64.0.1/cgnat",
		"http://localhost:8090/.well-known/jwks.json",
		"http://rebind.evil.com/metadata",
		"http://ipv6map.evil.com/loopback",
		"http://private.evil.com/rfc1918",
		"file:///etc/passwd",
		"gopher://93.184.216.34:70/",
		"https://user:pass@public.example.com/hook",
	}

	ctx := context.Background()
	for _, target := range blocked {
		if _, _, err := guard.ValidateURL(ctx, target); !errors.Is(err, ErrSSRFBlocked) {
			t.Errorf("expected ErrSSRFBlocked for %q, got: %v", target, err)
		}
	}

	// Valid public domain must pass.
	if _, ips, err := guard.ValidateURL(ctx, "https://public.example.com/webhook"); err != nil {
		t.Fatalf("expected public URL to pass, got error: %v", err)
	} else if len(ips) != 1 || ips[0].String() != "93.184.216.34" {
		t.Fatalf("unexpected resolved IPs: %v", ips)
	}
}

func TestSafeHTTPClientBlocksRedirect(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "http://169.254.169.254/latest/meta-data/", http.StatusFound)
	}))
	defer srv.Close()

	// Test CheckRedirect policy directly on a client configured with the same policy.
	guard := NewSSRFGuard()
	client := guard.SafeHTTPClient(3 * time.Second)
	if client.CheckRedirect == nil {
		t.Fatal("expected CheckRedirect to be configured")
	}
	if err := client.CheckRedirect(nil, nil); !errors.Is(err, ErrRedirectBlocked) {
		t.Fatalf("expected ErrRedirectBlocked, got: %v", err)
	}
}
