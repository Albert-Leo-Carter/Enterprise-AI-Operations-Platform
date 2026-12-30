package security

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

type staticResolver struct {
	records map[string][]net.IPAddr
}

func (r staticResolver) LookupIPAddr(_ context.Context, host string) ([]net.IPAddr, error) {
	if ips, ok := r.records[host]; ok {
		return ips, nil
	}
	return nil, errors.New("no such host")
}

func TestSSRFGuardBlocksPrivateLoopbackMetadataAndIPv6Mapped(t *testing.T) {
	guard := &SSRFGuard{
		AllowLoopback: false,
		Resolver: staticResolver{
			records: map[string][]net.IPAddr{
				"public.example.com":  {{IP: net.ParseIP("93.184.216.34")}},
				"rebind.internal.bad": {{IP: net.ParseIP("10.0.0.8")}},
				"ipv6mapped.bad":      {{IP: net.ParseIP("::ffff:169.254.169.254")}},
			},
		},
	}

	blockedURLs := []string{
		"http://127.0.0.1:8090/internal",
		"http://localhost:8090/admin",
		"http://10.0.0.1/secret",
		"http://172.16.5.4/secret",
		"http://192.168.1.10/secret",
		"http://169.254.169.254/latest/meta-data/",
		"http://[::1]:8080/",
		"http://[::ffff:127.0.0.1]:8080/",
		"http://[::ffff:169.254.169.254]/latest/meta-data/",
		"http://[fc00::1]/",
		"http://[fe80::1]/",
		"http://rebind.internal.bad/api",
		"http://ipv6mapped.bad/meta",
		"file:///etc/passwd",
		"gopher://93.184.216.34:70/",
	}

	for _, u := range blockedURLs {
		if _, _, err := guard.ValidateURL(context.Background(), u); !errors.Is(err, ErrSSRFBlocked) {
			t.Fatalf("expected ErrSSRFBlocked for %q, got %v", u, err)
		}
	}

	if _, ips, err := guard.ValidateURL(context.Background(), "https://public.example.com/v1/data"); err != nil || len(ips) != 1 {
		t.Fatalf("expected public URL to pass, got ips=%v err=%v", ips, err)
	}
}

func TestSafeHTTPClientDisablesRedirects(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "http://169.254.169.254/latest/meta-data/", http.StatusFound)
	}))
	defer srv.Close()

	// Allow loopback solely so we can reach the local httptest server and verify CheckRedirect stops at 302.
	guard := NewSSRFGuard(true)
	client := guard.NewSafeHTTPClient(5 * time.Second)
	resp, err := client.Get(srv.URL)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusFound {
		t.Fatalf("expected HTTP 302 without following redirect, got %d", resp.StatusCode)
	}
}

func TestCredentialCipherRoundTripAndKeyRotation(t *testing.T) {
	key1 := make([]byte, 32)
	key2 := make([]byte, 32)
	_, _ = rand.Read(key1)
	_, _ = rand.Read(key2)
	b1 := base64.StdEncoding.EncodeToString(key1)
	b2 := base64.StdEncoding.EncodeToString(key2)

	c1, err := NewCredentialCipher(b1, nil)
	if err != nil {
		t.Fatalf("create cipher 1: %v", err)
	}
	ct, err := c1.Encrypt(`{"api_key":"super-secret-token"}`)
	if err != nil {
		t.Fatalf("encrypt: %v", err)
	}
	if strings.Contains(ct, "super-secret-token") {
		t.Fatalf("ciphertext must not contain plaintext")
	}

	// Rotate to key2 as primary with key1 in legacy keys.
	c2, err := NewCredentialCipher(b2, []string{b1})
	if err != nil {
		t.Fatalf("create rotated cipher: %v", err)
	}
	pt, err := c2.Decrypt(ct)
	if err != nil {
		t.Fatalf("decrypt with legacy key: %v", err)
	}
	if pt != `{"api_key":"super-secret-token"}` {
		t.Fatalf("unexpected plaintext: %q", pt)
	}
}

func TestRedactMapAndString(t *testing.T) {
	redacted := RedactMap(map[string]any{
		"endpoint":      "https://user:s3cr3t@api.example.com/v1?api_key=abc123&page=1",
		"authorization": "Bearer eyJhbGciOiJSUzI1NiJ9.payload.sig",
		"nested": map[string]any{
			"password": "my-password",
			"safe":     "ok",
		},
	})

	if redacted["authorization"] != RedactedPlaceholder {
		t.Fatalf("expected authorization redacted, got %v", redacted["authorization"])
	}
	ep := redacted["endpoint"].(string)
	if strings.Contains(ep, "s3cr3t") || strings.Contains(ep, "abc123") {
		t.Fatalf("expected URL credentials redacted, got %q", ep)
	}
	nested := redacted["nested"].(map[string]any)
	if nested["password"] != RedactedPlaceholder || nested["safe"] != "ok" {
		t.Fatalf("unexpected nested redaction: %v", nested)
	}
}
