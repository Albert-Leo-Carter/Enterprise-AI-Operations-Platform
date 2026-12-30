package proxy

import (
	"bufio"
	"bytes"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/security"
)

func TestCircuitBreakerStateTransitions(t *testing.T) {
	now := time.Now()
	cb := NewCircuitBreaker(2, 10*time.Second, 2)
	cb.nowFunc = func() time.Time { return now }

	if !cb.Allow() || cb.State() != StateClosed {
		t.Fatal("expected breaker closed initially")
	}
	cb.RecordFailure()
	if cb.State() != StateClosed {
		t.Fatal("expected still closed after 1 failure")
	}
	cb.RecordFailure()
	if cb.State() != StateOpen {
		t.Fatal("expected open after reaching threshold=2")
	}
	if cb.Allow() {
		t.Fatal("expected open breaker to reject requests")
	}

	// Advance past reset timeout -> HALF_OPEN
	now = now.Add(11 * time.Second)
	if !cb.Allow() || cb.State() != StateHalfOpen {
		t.Fatal("expected transition to half_open after reset timeout")
	}
	if !cb.Allow() {
		t.Fatal("expected 2nd half_open probe allowed")
	}
	if cb.Allow() {
		t.Fatal("expected 3rd concurrent half_open probe rejected")
	}

	// Two successes close the breaker.
	cb.RecordSuccess()
	cb.RecordSuccess()
	if cb.State() != StateClosed {
		t.Fatalf("expected closed after 2 half_open successes, got %s", cb.State())
	}
}

func TestZeroBufferSSEStreamingAndPayloadLimit(t *testing.T) {
	// Mock M3 upstream emitting 5 EAOP SSE events with explicit flushes.
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/v1/ai/chat/completions":
			w.Header().Set("Content-Type", "text/event-stream")
			w.WriteHeader(http.StatusOK)
			flusher, ok := w.(http.Flusher)
			if !ok {
				t.Error("upstream ResponseWriter does not implement Flusher")
				return
			}
			events := []string{
				"event: message_start\ndata: {\"request_id\":\"gwreq-1\"}\n\n",
				"event: content_delta\ndata: {\"delta\":\"Hello \"}\n\n",
				"event: content_delta\ndata: {\"delta\":\"EAOP\"}\n\n",
				"event: usage\ndata: {\"total_tokens\":12}\n\n",
				"event: message_complete\ndata: {\"finish_reason\":\"stop\"}\n\n",
			}
			for _, ev := range events {
				_, _ = io.WriteString(w, ev)
				flusher.Flush()
				time.Sleep(5 * time.Millisecond)
			}
		case "/api/v1/ai/redirect":
			http.Redirect(w, r, "http://169.254.169.254/latest/meta-data/", http.StatusFound)
		default:
			w.WriteHeader(http.StatusInternalServerError)
		}
	}))
	defer upstream.Close()

	mgProxy, err := NewModelGateProxy(ProxyConfig{
		UpstreamURL:                   upstream.URL,
		MaxBodyBytes:                  128,
		UpstreamResponseHeaderTimeout: 10 * time.Second,
		SSRFGuard:                     security.NewSSRFGuard("127.0.0.1"),
		CircuitBreaker:                NewCircuitBreaker(2, 30*time.Second, 1),
	})
	if err != nil {
		t.Fatalf("NewModelGateProxy: %v", err)
	}

	proxySrv := httptest.NewServer(mgProxy)
	defer proxySrv.Close()

	// 1. SSE zero-buffer stream receives all 5 events and sets X-Accel-Buffering: no.
	resp, err := http.Post(proxySrv.URL+"/api/v1/ai/chat/completions", "application/json", strings.NewReader(`{"stream":true}`))
	if err != nil {
		t.Fatalf("SSE POST failed: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 for SSE stream, got %d", resp.StatusCode)
	}
	if resp.Header.Get("X-Accel-Buffering") != "no" {
		t.Fatalf("expected X-Accel-Buffering: no, got %q", resp.Header.Get("X-Accel-Buffering"))
	}

	scanner := bufio.NewScanner(resp.Body)
	var eventLines []string
	for scanner.Scan() {
		line := scanner.Text()
		if strings.HasPrefix(line, "event: ") {
			eventLines = append(eventLines, line)
		}
	}
	if len(eventLines) != 5 {
		t.Fatalf("expected 5 SSE events, got %d: %v", len(eventLines), eventLines)
	}

	// 2. Oversized payload (> 128 bytes) -> 413 MODELGATE_PAYLOAD_TOO_LARGE without tripping breaker.
	bigBody := bytes.Repeat([]byte("a"), 256)
	bigResp, err := http.Post(proxySrv.URL+"/api/v1/ai/chat/completions", "application/json", bytes.NewReader(bigBody))
	if err != nil {
		t.Fatalf("oversized POST failed: %v", err)
	}
	bodyBytes, _ := io.ReadAll(bigResp.Body)
	_ = bigResp.Body.Close()
	if bigResp.StatusCode != http.StatusRequestEntityTooLarge || !strings.Contains(string(bodyBytes), "MODELGATE_PAYLOAD_TOO_LARGE") {
		t.Fatalf("expected 413 MODELGATE_PAYLOAD_TOO_LARGE, got %d body=%s", bigResp.StatusCode, string(bodyBytes))
	}
	if mgProxy.Breaker().State() != StateClosed {
		t.Fatal("413 payload limit must not trip circuit breaker")
	}

	// 3. Proxy does NOT follow upstream 302 redirect automatically.
	noFollowClient := &http.Client{
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
	redirResp, err := noFollowClient.Get(proxySrv.URL + "/api/v1/ai/redirect")
	if err != nil {
		t.Fatalf("redirect request failed: %v", err)
	}
	_ = redirResp.Body.Close()
	if redirResp.StatusCode != http.StatusFound {
		t.Fatalf("expected proxy to pass through 302 without following redirect, got %d", redirResp.StatusCode)
	}

	// 4. Two upstream 500s open circuit breaker -> 3rd returns 503 MODELGATE_UPSTREAM_CIRCUIT_OPEN.
	for i := 0; i < 2; i++ {
		r500, err := http.Get(proxySrv.URL + "/api/v1/ai/boom")
		if err != nil {
			t.Fatalf("boom #%d failed: %v", i, err)
		}
		_ = r500.Body.Close()
	}
	cbResp, err := http.Get(proxySrv.URL + "/api/v1/ai/chat/completions")
	if err != nil {
		t.Fatalf("circuit open check failed: %v", err)
	}
	cbBody, _ := io.ReadAll(cbResp.Body)
	_ = cbResp.Body.Close()
	if cbResp.StatusCode != http.StatusServiceUnavailable || !strings.Contains(string(cbBody), "MODELGATE_UPSTREAM_CIRCUIT_OPEN") {
		t.Fatalf("expected 503 MODELGATE_UPSTREAM_CIRCUIT_OPEN, got %d body=%s", cbResp.StatusCode, string(cbBody))
	}
}

func TestCircuitBreakerConcurrentRace(t *testing.T) {
	cb := NewCircuitBreaker(10, 50*time.Millisecond, 3)
	var wg sync.WaitGroup
	for i := 0; i < 32; i++ {
		wg.Add(1)
		go func(idx int) {
			defer wg.Done()
			for j := 0; j < 20; j++ {
				if cb.Allow() {
					if (idx+j)%3 == 0 {
						cb.RecordFailure()
					} else {
						cb.RecordSuccess()
					}
				}
				_ = fmt.Sprintf("%s", cb.State())
			}
		}(i)
	}
	wg.Wait()
}
