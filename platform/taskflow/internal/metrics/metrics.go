package metrics

import (
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"
)

// Registry holds TaskFlow Prometheus metrics.
var (
	HTTPRequestsTotal = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "eaop_taskflow_http_requests_total",
			Help: "Total HTTP requests handled by eaop-taskflow-api.",
		},
		[]string{"method", "path", "status"},
	)

	HTTPRequestDuration = promauto.NewHistogramVec(
		prometheus.HistogramOpts{
			Name:    "eaop_taskflow_http_request_duration_seconds",
			Help:    "HTTP request latency in seconds.",
			Buckets: prometheus.DefBuckets,
		},
		[]string{"method", "path"},
	)

	RunsTotal = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "eaop_taskflow_runs_total",
			Help: "Total TaskFlow runs partitioned by final or transition status.",
		},
		[]string{"status"},
	)

	ActiveWorkers = promauto.NewGauge(
		prometheus.GaugeOpts{
			Name: "eaop_taskflow_active_workers",
			Help: "Current number of active goroutine workers executing runs.",
		},
	)

	DLQTotal = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "eaop_taskflow_dlq_total",
			Help: "Total dead-letter queue events (enqueued, redriven).",
		},
		[]string{"action"},
	)

	SSRFBlockedTotal = promauto.NewCounter(
		prometheus.CounterOpts{
			Name: "eaop_taskflow_ssrf_blocked_total",
			Help: "Total outbound requests blocked by SSRF guard.",
		},
	)

	LeaseErrorsTotal = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "eaop_taskflow_lease_errors_total",
			Help: "Total distributed Redis lease errors by kind.",
		},
		[]string{"kind"},
	)
)
