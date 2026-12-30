package api

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"time"

	"github.com/prometheus/client_golang/prometheus/promhttp"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/auth"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/limiter"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/proxy"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/security"
)

// RouterDeps aggregates dependencies for the ModelGate HTTP router.
type RouterDeps struct {
	Verifier             *auth.Verifier
	Limiter              limiter.Limiter
	Proxy                *proxy.ModelGateProxy
	RequireUpstreamReady bool
}

// NewRouter builds the complete HTTP handler with /health/live, /health/ready, /metrics,
// and the authenticated, rate-limited, zero-buffer SSE proxy pipeline on /api/v1/ai/.
func NewRouter(deps RouterDeps) http.Handler {
	mux := http.NewServeMux()

	mux.HandleFunc("GET /health/live", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]any{
			"status":  "alive",
			"service": "eaop-modelgate-proxy",
		})
	})

	mux.HandleFunc("GET /health/ready", func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
		defer cancel()

		ready := true
		redisStatus := "ok"
		if deps.Limiter == nil {
			redisStatus = "unavailable"
			ready = false
		} else if err := deps.Limiter.ProbeHealth(ctx); err != nil {
			redisStatus = "error: " + security.RedactString(err.Error())
			ready = false
		}

		upstreamStatus := "ok"
		if deps.Proxy == nil {
			upstreamStatus = "unavailable"
			if deps.RequireUpstreamReady {
				ready = false
			}
		} else if err := deps.Proxy.ProbeUpstream(ctx); err != nil {
			upstreamStatus = "degraded: " + security.RedactString(err.Error())
			if deps.RequireUpstreamReady {
				ready = false
			}
		}

		cbState := "closed"
		if deps.Proxy != nil && deps.Proxy.Breaker() != nil {
			cbState = deps.Proxy.Breaker().State().String()
		}

		code := http.StatusOK
		overall := "ready"
		if !ready {
			code = http.StatusServiceUnavailable
			overall = "not_ready"
		}
		writeJSON(w, code, map[string]any{
			"status":          overall,
			"service":         "eaop-modelgate-proxy",
			"redis":           redisStatus,
			"upstream":        upstreamStatus,
			"circuit_breaker": cbState,
		})
	})

	mux.Handle("GET /metrics", promhttp.Handler())

	// Protected AI data-plane pipeline:
	// IAM RS256 JWKS Auth + Anti-Tenant-Spoof + HQ Read-Only -> Redis 7 Atomic Lua Limiter -> SSE ReverseProxy
	aiPipeline := auth.Middleware(deps.Verifier)(rateLimitMiddleware(deps.Limiter)(deps.Proxy))
	mux.Handle("/api/v1/ai/", aiPipeline)

	return mux
}

func rateLimitMiddleware(lim limiter.Limiter) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if lim == nil {
				writeError(w, http.StatusServiceUnavailable, "MODELGATE_LIMITER_UNAVAILABLE", "Rate limiter is not configured")
				return
			}
			id, ok := auth.FromContext(r.Context())
			if !ok {
				writeError(w, http.StatusUnauthorized, "MISSING_IDENTITY", "Verified IAM identity missing from context")
				return
			}

			permit, err := lim.Acquire(r.Context(), id.TenantID, id.UserID)
			if err != nil {
				var rej *limiter.RejectionError
				if errors.As(err, &rej) {
					w.Header().Set("Retry-After", "5")
					writeError(w, http.StatusTooManyRequests, rej.Reason, "ModelGate rate limit or concurrency slot exceeded")
					return
				}
				if errors.Is(err, limiter.ErrLimiterUnavailable) {
					writeError(w, http.StatusServiceUnavailable, "MODELGATE_REDIS_UNAVAILABLE", "Redis rate limiter unavailable (fail-closed)")
					return
				}
				writeError(w, http.StatusServiceUnavailable, "MODELGATE_LIMITER_ERROR", "Rate limiter error")
				return
			}

			// Guarantee atomic slot release even when client cancels SSE stream (use detached timeout context).
			defer func() {
				relCtx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
				defer cancel()
				_ = permit.Release(relCtx)
			}()

			next.ServeHTTP(w, r)
		})
	}
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func writeError(w http.ResponseWriter, status int, code, message string) {
	writeJSON(w, status, map[string]any{
		"error": map[string]any{
			"code":    code,
			"message": message,
		},
	})
}
