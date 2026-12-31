package metrics

import (
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"
)

// Prometheus metrics for eaop-modelgate-proxy.
var (
	HTTPRequestsTotal = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "eaop_modelgate_http_requests_total",
			Help: "Total HTTP requests handled by eaop-modelgate-proxy.",
		},
		[]string{"method", "path", "status"},
	)

	ActiveSSEConnections = promauto.NewGauge(
		prometheus.GaugeOpts{
			Name: "eaop_modelgate_active_sse_connections",
			Help: "Current number of active zero-buffer SSE streaming connections.",
		},
	)

	RateLimitRejectedTotal = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "eaop_modelgate_rate_limit_rejected_total",
			Help: "Total requests rejected by Redis 7 atomic Lua rate limiter or concurrency control.",
		},
		[]string{"reason"},
	)

	UpstreamDurationSeconds = promauto.NewHistogramVec(
		prometheus.HistogramOpts{
			Name:    "eaop_modelgate_upstream_duration_seconds",
			Help:    "Upstream M3 Model Gateway latency distribution in seconds.",
			Buckets: []float64{0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60},
		},
		[]string{"method", "path", "status", "stream"},
	)

	CircuitBreakerState = promauto.NewGauge(
		prometheus.GaugeOpts{
			Name: "eaop_modelgate_circuit_breaker_state",
			Help: "Current upstream circuit breaker state (0=closed, 1=open, 2=half_open).",
		},
	)

	SSRFBlockedTotal = promauto.NewCounter(
		prometheus.CounterOpts{
			Name: "eaop_modelgate_ssrf_blocked_total",
			Help: "Total upstream requests blocked by Go SSRF guard.",
		},
	)

	RedisErrorsTotal = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "eaop_modelgate_redis_errors_total",
			Help: "Total Redis 7 limiter/probe errors by operation.",
		},
		[]string{"op"},
	)
)
