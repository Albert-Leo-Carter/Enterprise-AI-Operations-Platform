package api

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/auth"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/limiter"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/proxy"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/security"
)

func makeToken(t *testing.T, priv *rsa.PrivateKey, tenantID, userID uuid.UUID, roles []string, hq bool) string {
	t.Helper()
	hdr, _ := json.Marshal(map[string]string{"alg": "RS256", "typ": "JWT", "kid": "k-api"})
	pay, _ := json.Marshal(map[string]any{
		"iss":                       "eaop-iam",
		"aud":                       "eaop-platform",
		"sub":                       userID.String(),
		"tid":                       tenantID.String(),
		"tcode":                     "CORP-A",
		"ttype":                     "SUBSIDIARY",
		"jti":                       uuid.NewString(),
		"iat":                       time.Now().Unix(),
		"exp":                       time.Now().Add(10 * time.Minute).Unix(),
		"roles":                     roles,
		"is_hq_supervisory_session": hq,
	})
	signing := base64.RawURLEncoding.EncodeToString(hdr) + "." + base64.RawURLEncoding.EncodeToString(pay)
	sum := sha256.Sum256([]byte(signing))
	sig, err := rsa.SignPKCS1v15(rand.Reader, priv, crypto.SHA256, sum[:])
	if err != nil {
		t.Fatalf("sign token: %v", err)
	}
	return signing + "." + base64.RawURLEncoding.EncodeToString(sig)
}

func TestEndToEndRouterProbesMetricsAuthAndSSEDisconnectRelease(t *testing.T) {
	priv, _ := rsa.GenerateKey(rand.Reader, 2048)
	verifier, err := auth.NewStaticVerifier("eaop-iam", "eaop-platform", auth.JWKSet{
		Keys: []auth.JWK{auth.PublicKeyToJWK("k-api", &priv.PublicKey)},
	})
	if err != nil {
		t.Fatalf("NewStaticVerifier: %v", err)
	}

	streamStarted := make(chan struct{}, 1)
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/health/ready":
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write([]byte(`{"status":"ok"}`))
		case "/api/v1/ai/models":
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusOK)
			_ = json.NewEncoder(w).Encode(map[string]string{
				"tenant": r.Header.Get("X-Tenant-Id"),
				"user":   r.Header.Get("X-User-Id"),
				"via":    r.Header.Get("X-Forwarded-By"),
			})
		case "/api/v1/ai/chat/completions":
			w.Header().Set("Content-Type", "text/event-stream")
			w.WriteHeader(http.StatusOK)
			flusher := w.(http.Flusher)
			_, _ = io.WriteString(w, "event: message_start\ndata: {}\n\n")
			flusher.Flush()
			select {
			case streamStarted <- struct{}{}:
			default:
			}
			// Hold stream open until client disconnects.
			<-r.Context().Done()
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer upstream.Close()

	redisURL := strings.TrimSpace(os.Getenv("MODELGATE_REDIS_TEST_URL"))
	requireLive := os.Getenv("EAOP_REQUIRE_LIVE_REDIS") == "1"
	if requireLive && redisURL == "" {
		t.Fatal("EAOP_REQUIRE_LIVE_REDIS=1 is set but MODELGATE_REDIS_TEST_URL is empty")
	}

	failClosed := redisURL != ""
	rl, err := limiter.NewRedisLimiter(redisURL, limiter.RequiredPrefix, failClosed, limiter.Limits{
		TenantRPM:         50,
		UserRPM:           50,
		TenantConcurrency: 2,
		UserConcurrency:   2,
		RPMTTLSeconds:     120,
		ConcTTLSeconds:    120,
	})
	if err != nil {
		t.Fatalf("NewRedisLimiter: %v", err)
	}
	defer func() { _ = rl.Close() }()

	mgProxy, err := proxy.NewModelGateProxy(proxy.ProxyConfig{
		UpstreamURL:                   upstream.URL,
		UpstreamHealthPath:            "/health/ready",
		MaxBodyBytes:                  1024 * 1024,
		UpstreamResponseHeaderTimeout: 10 * time.Second,
		SSRFGuard:                     security.NewSSRFGuard("127.0.0.1"),
		CircuitBreaker:                proxy.NewCircuitBreaker(5, 30*time.Second, 2),
	})
	if err != nil {
		t.Fatalf("NewModelGateProxy: %v", err)
	}

	srv := httptest.NewServer(NewRouter(RouterDeps{
		Verifier:             verifier,
		Limiter:              rl,
		Proxy:                mgProxy,
		RequireUpstreamReady: true,
	}))
	defer srv.Close()

	// 1. /health/live & /health/ready & /metrics
	liveResp, err := http.Get(srv.URL + "/health/live")
	if err != nil || liveResp.StatusCode != http.StatusOK {
		t.Fatalf("expected /health/live 200, got resp=%v err=%v", liveResp, err)
	}
	_ = liveResp.Body.Close()

	readyResp, err := http.Get(srv.URL + "/health/ready")
	if err != nil || readyResp.StatusCode != http.StatusOK {
		t.Fatalf("expected /health/ready 200, got resp=%v err=%v", readyResp, err)
	}
	_ = readyResp.Body.Close()

	// 2. Authenticated GET forwards verified X-Tenant-Id & X-User-Id & X-Forwarded-By.
	tenantID := uuid.New()
	userID := uuid.New()
	tok := makeToken(t, priv, tenantID, userID, []string{"AI_USER"}, false)

	req, _ := http.NewRequest(http.MethodGet, srv.URL+"/api/v1/ai/models", nil)
	req.Header.Set("Authorization", "Bearer "+tok)
	req.Header.Set("X-User-Id", "attacker-spoof")
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("GET /api/v1/ai/models: %v", err)
	}
	var echoed map[string]string
	_ = json.NewDecoder(res.Body).Decode(&echoed)
	_ = res.Body.Close()
	if res.StatusCode != http.StatusOK || echoed["tenant"] != tenantID.String() || echoed["user"] != userID.String() || echoed["via"] != "eaop-modelgate-proxy" {
		t.Fatalf("unexpected proxied response: status=%d body=%v", res.StatusCode, echoed)
	}

	// 3. Client disconnects mid-SSE stream -> concurrency slot MUST be atomically released back to 0.
	sseCtx, cancelSSE := context.WithCancel(context.Background())
	sseReq, _ := http.NewRequestWithContext(sseCtx, http.MethodPost, srv.URL+"/api/v1/ai/chat/completions", strings.NewReader(`{"stream":true}`))
	sseReq.Header.Set("Authorization", "Bearer "+tok)
	sseReq.Header.Set("Content-Type", "application/json")

	sseDone := make(chan struct{})
	go func() {
		defer close(sseDone)
		sseResp, sseErr := http.DefaultClient.Do(sseReq)
		if sseErr == nil && sseResp != nil {
			_, _ = io.Copy(io.Discard, sseResp.Body)
			_ = sseResp.Body.Close()
		}
	}()

	select {
	case <-streamStarted:
	case <-time.After(3 * time.Second):
		t.Fatal("timed out waiting for SSE stream start")
	}

	// Simulate client network disconnect.
	cancelSSE()
	<-sseDone

	// Poll briefly for deferred Redis slot release to complete.
	deadline := time.Now().Add(2 * time.Second)
	for {
		conc, cErr := rl.GetConcurrency(context.Background(), tenantID)
		if cErr == nil && conc == 0 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("expected concurrency slot released to 0 after SSE disconnect, got %d (err=%v)", conc, cErr)
		}
		time.Sleep(25 * time.Millisecond)
	}

	// 4. Verify Prometheus /metrics exposes ModelGate custom metrics.
	mResp, err := http.Get(srv.URL + "/metrics")
	if err != nil || mResp.StatusCode != http.StatusOK {
		t.Fatalf("expected /metrics 200, got resp=%v err=%v", mResp, err)
	}
	mBody, _ := io.ReadAll(mResp.Body)
	_ = mResp.Body.Close()
	for _, metricName := range []string{
		"eaop_modelgate_active_sse_connections",
		"eaop_modelgate_upstream_duration_seconds",
		"eaop_modelgate_http_requests_total",
	} {
		if !strings.Contains(string(mBody), metricName) {
			t.Fatalf("expected Prometheus metric %q in /metrics output", metricName)
		}
	}
}
