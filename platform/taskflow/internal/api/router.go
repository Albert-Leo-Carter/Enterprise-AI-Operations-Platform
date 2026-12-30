package api

import (
	"net/http"
	"strconv"
	"time"

	"github.com/prometheus/client_golang/prometheus/promhttp"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/auth"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/metrics"
)

type statusRecorder struct {
	http.ResponseWriter
	status int
}

func (r *statusRecorder) WriteHeader(code int) {
	r.status = code
	r.ResponseWriter.WriteHeader(code)
}

// NewRouter constructs the HTTP mux with unauthenticated probes/metrics and zero-trust IAM protected APIs.
func NewRouter(h *Handler, verifier *auth.Verifier) http.Handler {
	root := http.NewServeMux()

	// Operational probes & Prometheus metrics (unauthenticated on internal cluster network)
	root.HandleFunc("GET /health/live", h.HealthLive)
	root.HandleFunc("GET /health/ready", h.HealthReady)
	root.Handle("GET /metrics", promhttp.Handler())

	// Zero-trust IAM protected TaskFlow business routes
	protected := http.NewServeMux()
	protected.HandleFunc("POST /api/v1/taskflow/jobs", h.CreateJob)
	protected.HandleFunc("GET /api/v1/taskflow/jobs", h.ListJobs)
	protected.HandleFunc("GET /api/v1/taskflow/jobs/{id}", h.GetJob)
	protected.HandleFunc("PATCH /api/v1/taskflow/jobs/{id}", h.PatchJob)

	protected.HandleFunc("POST /api/v1/taskflow/runs", h.CreateRun)
	protected.HandleFunc("GET /api/v1/taskflow/runs", h.ListRuns)
	protected.HandleFunc("GET /api/v1/taskflow/runs/{id}", h.GetRun)
	protected.HandleFunc("POST /api/v1/taskflow/runs/{id}/cancel", h.CancelRun)

	protected.HandleFunc("GET /api/v1/taskflow/dlq", h.ListDLQ)
	protected.HandleFunc("POST /api/v1/taskflow/dlq/{id}/redrive", h.RedriveDLQ)

	root.Handle("/api/v1/taskflow/", auth.Middleware(verifier)(protected))

	return instrumentHTTP(root)
}

func instrumentHTTP(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		rec := &statusRecorder{ResponseWriter: w, status: http.StatusOK}
		next.ServeHTTP(rec, r)
		duration := time.Since(start).Seconds()
		metrics.HTTPRequestsTotal.WithLabelValues(r.Method, r.URL.Path, strconv.Itoa(rec.status)).Inc()
		metrics.HTTPRequestDuration.WithLabelValues(r.Method, r.URL.Path).Observe(duration)
	})
}
