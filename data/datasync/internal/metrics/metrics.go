package metrics

import (
	"fmt"
	"net/http"
	"sync/atomic"
)

// Registry holds lock-free atomic counters/gauges exported at /metrics in Prometheus format.
type Registry struct {
	HTTPRequestsTotal    atomic.Int64
	SyncRunsSucceeded    atomic.Int64
	SyncRunsFailed       atomic.Int64
	SyncRunsTooLarge     atomic.Int64
	SyncRunsTimedOut     atomic.Int64
	SyncRecordsTotal     atomic.Int64
	SyncBytesTotal       atomic.Int64
	SSRFBlockedTotal     atomic.Int64
	RedisLockErrorsTotal atomic.Int64
	ActiveSyncRuns       atomic.Int64
}

// NewRegistry initializes a metrics registry.
func NewRegistry() *Registry {
	return &Registry{}
}

// Handler serves Prometheus text exposition format 0.0.4.
func (r *Registry) Handler(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	fmt.Fprintf(w, "# HELP eaop_datasync_http_requests_total Total HTTP requests handled by eaop-datasync-api.\n")
	fmt.Fprintf(w, "# TYPE eaop_datasync_http_requests_total counter\n")
	fmt.Fprintf(w, "eaop_datasync_http_requests_total %d\n", r.HTTPRequestsTotal.Load())

	fmt.Fprintf(w, "# HELP eaop_datasync_sync_runs_total Total DataSync runs by terminal status.\n")
	fmt.Fprintf(w, "# TYPE eaop_datasync_sync_runs_total counter\n")
	fmt.Fprintf(w, "eaop_datasync_sync_runs_total{status=\"succeeded\"} %d\n", r.SyncRunsSucceeded.Load())
	fmt.Fprintf(w, "eaop_datasync_sync_runs_total{status=\"failed\"} %d\n", r.SyncRunsFailed.Load())
	fmt.Fprintf(w, "eaop_datasync_sync_runs_total{status=\"payload_too_large\"} %d\n", r.SyncRunsTooLarge.Load())
	fmt.Fprintf(w, "eaop_datasync_sync_runs_total{status=\"timed_out\"} %d\n", r.SyncRunsTimedOut.Load())

	fmt.Fprintf(w, "# HELP eaop_datasync_sync_records_total Total records streamed through DataSync pipelines.\n")
	fmt.Fprintf(w, "# TYPE eaop_datasync_sync_records_total counter\n")
	fmt.Fprintf(w, "eaop_datasync_sync_records_total %d\n", r.SyncRecordsTotal.Load())

	fmt.Fprintf(w, "# HELP eaop_datasync_sync_bytes_total Total payload bytes streamed through DataSync pipelines.\n")
	fmt.Fprintf(w, "# TYPE eaop_datasync_sync_bytes_total counter\n")
	fmt.Fprintf(w, "eaop_datasync_sync_bytes_total %d\n", r.SyncBytesTotal.Load())

	fmt.Fprintf(w, "# HELP eaop_datasync_ssrf_blocked_total Total outbound requests blocked by SSRF guard.\n")
	fmt.Fprintf(w, "# TYPE eaop_datasync_ssrf_blocked_total counter\n")
	fmt.Fprintf(w, "eaop_datasync_ssrf_blocked_total %d\n", r.SSRFBlockedTotal.Load())

	fmt.Fprintf(w, "# HELP eaop_datasync_redis_lock_errors_total Total Redis distributed lock fail-closed errors.\n")
	fmt.Fprintf(w, "# TYPE eaop_datasync_redis_lock_errors_total counter\n")
	fmt.Fprintf(w, "eaop_datasync_redis_lock_errors_total %d\n", r.RedisLockErrorsTotal.Load())

	fmt.Fprintf(w, "# HELP eaop_datasync_active_sync_runs Currently executing DataSync runs.\n")
	fmt.Fprintf(w, "# TYPE eaop_datasync_active_sync_runs gauge\n")
	fmt.Fprintf(w, "eaop_datasync_active_sync_runs %d\n", r.ActiveSyncRuns.Load())
}
