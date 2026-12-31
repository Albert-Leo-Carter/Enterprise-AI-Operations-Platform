package proxy

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/auth"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/metrics"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/security"
)

// ProxyConfig configures the ModelGate zero-buffer SSE reverse proxy.
type ProxyConfig struct {
	UpstreamURL                   string
	UpstreamHealthPath            string
	MaxBodyBytes                  int64
	UpstreamResponseHeaderTimeout time.Duration
	SSRFGuard                     *security.SSRFGuard
	CircuitBreaker                *CircuitBreaker
	Logger                        *slog.Logger
}

// ModelGateProxy wraps httputil.ReverseProxy with zero-buffer SSE flushing,
// SSRF protection, circuit breaking, payload limits, and PII/API key log redaction.
type ModelGateProxy struct {
	upstreamURL        *url.URL
	upstreamHealthPath string
	maxBodyBytes       int64
	ssrfGuard          *security.SSRFGuard
	breaker            *CircuitBreaker
	reverseProxy       *httputil.ReverseProxy
	healthClient       *http.Client
	logger             *slog.Logger
}

// NewModelGateProxy constructs a validated ModelGateProxy.
func NewModelGateProxy(cfg ProxyConfig) (*ModelGateProxy, error) {
	if cfg.SSRFGuard == nil {
		cfg.SSRFGuard = security.NewSSRFGuard()
	}
	parsed, err := url.Parse(strings.TrimSpace(cfg.UpstreamURL))
	if err != nil || parsed.Scheme == "" || parsed.Host == "" {
		return nil, fmt.Errorf("invalid upstream URL %q", cfg.UpstreamURL)
	}
	if strings.ToLower(parsed.Scheme) != "http" && strings.ToLower(parsed.Scheme) != "https" {
		return nil, fmt.Errorf("%w: unsupported upstream scheme %q", security.ErrSSRFBlocked, parsed.Scheme)
	}
	if parsed.User != nil {
		return nil, fmt.Errorf("%w: embedded credentials in upstream URL are forbidden", security.ErrSSRFBlocked)
	}

	if cfg.MaxBodyBytes <= 0 {
		cfg.MaxBodyBytes = 2 * 1024 * 1024
	}
	if cfg.UpstreamHealthPath == "" {
		cfg.UpstreamHealthPath = "/health/ready"
	}
	if cfg.CircuitBreaker == nil {
		cfg.CircuitBreaker = NewCircuitBreaker(5, 30*time.Second, 2)
	}
	if cfg.Logger == nil {
		cfg.Logger = slog.Default()
	}

	p := &ModelGateProxy{
		upstreamURL:        parsed,
		upstreamHealthPath: cfg.UpstreamHealthPath,
		maxBodyBytes:       cfg.MaxBodyBytes,
		ssrfGuard:          cfg.SSRFGuard,
		breaker:            cfg.CircuitBreaker,
		healthClient:       cfg.SSRFGuard.SafeHTTPClient(3 * time.Second),
		logger:             cfg.Logger,
	}

	rp := &httputil.ReverseProxy{
		// FlushInterval: -1 guarantees zero-buffer immediate flushing for every SSE frame.
		FlushInterval: -1,
		Transport:     cfg.SSRFGuard.SafeTransport(cfg.UpstreamResponseHeaderTimeout),
		Rewrite: func(pr *httputil.ProxyRequest) {
			pr.SetURL(p.upstreamURL)
			pr.Out.Host = p.upstreamURL.Host
			pr.SetXForwarded()

			// Propagate verified IAM identity context and X-Trace-Id to M3 control plane.
			if id, ok := auth.FromContext(pr.In.Context()); ok {
				auth.InjectForwardHeaders(pr.Out.Header, id)
			}
		},
		ModifyResponse: p.modifyResponse,
		ErrorHandler:   p.errorHandler,
	}
	p.reverseProxy = rp

	return p, nil
}

// ServeHTTP enforces payload size limits, circuit breaker state, and proxies to M3 with zero-buffer SSE streaming.
func (p *ModelGateProxy) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	// Fast-path reject oversized payloads when Content-Length is known.
	if r.ContentLength > p.maxBodyBytes {
		writeProxyError(w, http.StatusRequestEntityTooLarge, "MODELGATE_PAYLOAD_TOO_LARGE", fmt.Sprintf("Request body exceeds maximum allowed %d bytes", p.maxBodyBytes))
		return
	}

	// Enforce hard byte cap on chunked / unknown-length bodies as well.
	if r.Body != nil {
		r.Body = http.MaxBytesReader(w, r.Body, p.maxBodyBytes)
	}

	// Circuit breaker gate.
	if !p.breaker.Allow() {
		metrics.HTTPRequestsTotal.WithLabelValues(r.Method, normalizeMetricPath(r.URL.Path), "503").Inc()
		writeProxyError(w, http.StatusServiceUnavailable, "MODELGATE_UPSTREAM_CIRCUIT_OPEN", "Upstream M3 Model Gateway circuit breaker is open")
		return
	}

	start := time.Now()
	sw := &statusCapturingWriter{ResponseWriter: w, statusCode: http.StatusOK}
	p.reverseProxy.ServeHTTP(sw, r)

	duration := time.Since(start).Seconds()
	pathLabel := normalizeMetricPath(r.URL.Path)
	statusLabel := strconv.Itoa(sw.statusCode)
	streamLabel := "false"
	if strings.Contains(strings.ToLower(sw.Header().Get("Content-Type")), "text/event-stream") {
		streamLabel = "true"
	}

	metrics.HTTPRequestsTotal.WithLabelValues(r.Method, pathLabel, statusLabel).Inc()
	metrics.UpstreamDurationSeconds.WithLabelValues(r.Method, pathLabel, statusLabel, streamLabel).Observe(duration)
}

func (p *ModelGateProxy) modifyResponse(resp *http.Response) error {
	if resp.StatusCode >= http.StatusInternalServerError {
		p.breaker.RecordFailure()
	} else {
		p.breaker.RecordSuccess()
	}

	if resp.Request != nil {
		if id, ok := auth.FromContext(resp.Request.Context()); ok && id.TraceID != "" {
			resp.Header.Set("X-Trace-Id", id.TraceID)
		}
	}

	// Zero-buffer SSE stream handling and active connection gauge tracking.
	if strings.Contains(strings.ToLower(resp.Header.Get("Content-Type")), "text/event-stream") {
		resp.Header.Set("X-Accel-Buffering", "no")
		resp.Header.Set("Cache-Control", "no-cache")
		metrics.ActiveSSEConnections.Inc()
		resp.Body = &sseTrackingBody{ReadCloser: resp.Body}
	}

	return nil
}

func (p *ModelGateProxy) errorHandler(w http.ResponseWriter, r *http.Request, err error) {
	var maxBytesErr *http.MaxBytesError
	if errors.As(err, &maxBytesErr) {
		writeProxyError(w, http.StatusRequestEntityTooLarge, "MODELGATE_PAYLOAD_TOO_LARGE", fmt.Sprintf("Request body exceeds maximum allowed %d bytes", p.maxBodyBytes))
		return
	}

	if errors.Is(err, context.Canceled) {
		p.logger.Info("modelgate client disconnected during proxy stream",
			"path", r.URL.Path,
			"error", security.RedactString(err.Error()),
		)
		return
	}

	if errors.Is(err, security.ErrSSRFBlocked) {
		p.logger.Warn("modelgate upstream blocked by SSRF guard",
			"path", r.URL.Path,
			"error", security.RedactString(err.Error()),
		)
		writeProxyError(w, http.StatusForbidden, "MODELGATE_SSRF_BLOCKED", "Upstream target rejected by SSRF policy")
		return
	}

	p.breaker.RecordFailure()
	sanitized := security.RedactString(err.Error())
	p.logger.Error("modelgate upstream proxy error",
		"method", r.Method,
		"path", r.URL.Path,
		"error", sanitized,
	)

	if errors.Is(err, context.DeadlineExceeded) || os.IsTimeout(err) {
		writeProxyError(w, http.StatusGatewayTimeout, "MODELGATE_UPSTREAM_TIMEOUT", "Upstream M3 Model Gateway timed out")
		return
	}
	writeProxyError(w, http.StatusBadGateway, "MODELGATE_UPSTREAM_ERROR", "Upstream M3 Model Gateway unavailable")
}

// ProbeUpstream checks the upstream M3 health endpoint via SSRF-guarded client with redirects disabled.
func (p *ModelGateProxy) ProbeUpstream(ctx context.Context) error {
	healthURL := p.upstreamURL.ResolveReference(&url.URL{Path: p.upstreamHealthPath}).String()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, healthURL, nil)
	if err != nil {
		return err
	}
	resp, err := p.healthClient.Do(req)
	if err != nil {
		return fmt.Errorf("upstream probe failed: %s", security.RedactString(err.Error()))
	}
	defer func() {
		_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
		_ = resp.Body.Close()
	}()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("upstream health returned HTTP %d", resp.StatusCode)
	}
	return nil
}

// Breaker returns the underlying circuit breaker (for observability and tests).
func (p *ModelGateProxy) Breaker() *CircuitBreaker {
	return p.breaker
}

type sseTrackingBody struct {
	io.ReadCloser
	once sync.Once
}

func (b *sseTrackingBody) Close() error {
	b.once.Do(func() {
		metrics.ActiveSSEConnections.Dec()
	})
	return b.ReadCloser.Close()
}

type statusCapturingWriter struct {
	http.ResponseWriter
	statusCode int
	wrote      bool
}

func (w *statusCapturingWriter) WriteHeader(code int) {
	if !w.wrote {
		w.statusCode = code
		w.wrote = true
	}
	w.ResponseWriter.WriteHeader(code)
}

func (w *statusCapturingWriter) Write(b []byte) (int, error) {
	if !w.wrote {
		w.statusCode = http.StatusOK
		w.wrote = true
	}
	return w.ResponseWriter.Write(b)
}

// Flush forwards http.Flusher so httputil.ReverseProxy FlushInterval=-1 works without buffering.
func (w *statusCapturingWriter) Flush() {
	if f, ok := w.ResponseWriter.(http.Flusher); ok {
		f.Flush()
	}
}

// Unwrap supports http.ResponseController (Go 1.20+).
func (w *statusCapturingWriter) Unwrap() http.ResponseWriter {
	return w.ResponseWriter
}

func normalizeMetricPath(path string) string {
	switch {
	case strings.HasPrefix(path, "/api/v1/ai/chat/completions"):
		return "/api/v1/ai/chat/completions"
	case strings.HasPrefix(path, "/api/v1/ai/embeddings"):
		return "/api/v1/ai/embeddings"
	case strings.HasPrefix(path, "/api/v1/ai/rerank"):
		return "/api/v1/ai/rerank"
	case strings.HasPrefix(path, "/api/v1/ai/"):
		return "/api/v1/ai/*"
	default:
		return "/other"
	}
}

func writeProxyError(w http.ResponseWriter, status int, code, message string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(map[string]any{
		"error": map[string]any{
			"code":    code,
			"message": message,
		},
	})
}
