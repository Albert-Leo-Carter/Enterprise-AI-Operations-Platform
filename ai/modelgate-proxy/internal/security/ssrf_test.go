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

func (s *stubResolver) LookupIPAddr(_ context.Context, host string) ([]net.IPAddr, error) {
	if ips, ok := s.records[host]; ok {
		return ips, nil
	}
	return nil, errors.New("no such host")
}

func TestSSRFGuardBlocksUnsafeTargets(t *testing.T) {
	g := NewSSRFGuard()
	g.Resolver = &stubResolver{
		records: map[string][]net.IPAddr{
			"public.example.com": {{IP: net.ParseIP("93.184.216.34")}},
			"rebind.evil.com":    {{IP: net.ParseIP("10.0.0.8")}},
			"meta.evil.com":      {{IP: net.ParseIP("169.254.169.254")}},
		},
	}

	blocked := []string{
		"",
		"file:///etc/passwd",
		"gopher://127.0.0.1:6379/",
		"http://user:pass@public.example.com/v1",
		"http://localhost:8003/health",
		"http://eaop-ai-gateway.internal:8003/health",
		"http://127.0.0.1:8003/health",
		"http://[::1]:8003/health",
		"http://[::ffff:127.0.0.1]:8003/health",
		"http://169.254.169.254/latest/meta-data/",
		"http://10.0.0.5:8003/health",
		"http://192.168.1.10:8003/health",
		"http://rebind.evil.com/api",
		"http://meta.evil.com/api",
	}

	ctx := context.Background()
	for _, raw := range blocked {
		if _, _, err := g.ValidateURL(ctx, raw); !errors.Is(err, ErrSSRFBlocked) {
			t.Fatalf("expected ErrSSRFBlocked for %q, got: %v", raw, err)
		}
	}

	if _, ips, err := g.ValidateURL(ctx, "https://public.example.com/v1/chat"); err != nil || len(ips) != 1 {
		t.Fatalf("expected public.example.com allowed, got ips=%v err=%v", ips, err)
	}
}

func TestSSRFGuardAllowlistPermitsInternalControlPlaneButBlocksMetadata(t *testing.T) {
	g := NewSSRFGuard("eaop-ai-gateway", "127.0.0.1", "169.254.169.254")
	g.Resolver = &stubResolver{
		records: map[string][]net.IPAddr{
			"eaop-ai-gateway": {{IP: net.ParseIP("172.20.0.15")}},
		},
	}

	ctx := context.Background()
	if _, ips, err := g.ValidateURL(ctx, "http://eaop-ai-gateway:8003/api/v1/ai/chat/completions"); err != nil || len(ips) != 1 {
		t.Fatalf("expected allowlisted internal host permitted, got ips=%v err=%v", ips, err)
	}
	if _, _, err := g.ValidateURL(ctx, "http://127.0.0.1:8003/health/ready"); err != nil {
		t.Fatalf("expected allowlisted 127.0.0.1 permitted for local test, got: %v", err)
	}
	// Cloud metadata IP MUST remain blocked even if accidentally added to allowlist!
	if _, _, err := g.ValidateURL(ctx, "http://169.254.169.254/latest/meta-data/"); !errors.Is(err, ErrSSRFBlocked) {
		t.Fatalf("expected metadata IP unconditionally blocked, got: %v", err)
	}
}

func TestSafeHTTPClientBlocksRedirects(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "http://169.254.169.254/latest/meta-data/", http.StatusFound)
	}))
	defer srv.Close()

	g := NewSSRFGuard("127.0.0.1")
	client := g.SafeHTTPClient(5 * time.Second)

	resp, err := client.Get(srv.URL)
	if resp != nil {
		_ = resp.Body.Close()
	}
	if !errors.Is(err, ErrRedirectBlocked) {
		t.Fatalf("expected ErrRedirectBlocked, got: %v", err)
	}
}
