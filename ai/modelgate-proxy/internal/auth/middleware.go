package auth

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"

	"github.com/google/uuid"
)

type ctxKey struct{}

// WithIdentity attaches a verified Identity to a request context.
func WithIdentity(ctx context.Context, id Identity) context.Context {
	return context.WithValue(ctx, ctxKey{}, id)
}

// FromContext retrieves the verified Identity from context.
func FromContext(ctx context.Context) (Identity, bool) {
	id, ok := ctx.Value(ctxKey{}).(Identity)
	return id, ok
}

// Middleware enforces zero-trust RS256 IAM authentication, blocks X-Tenant-Id spoofing,
// and enforces GROUP_HQ_SUPERVISORY_VIEW strictly read-only (blocks POST/PUT/PATCH/DELETE inference/write calls with 403).
func Middleware(verifier *Verifier) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			authHeader := strings.TrimSpace(r.Header.Get("Authorization"))
			if !strings.HasPrefix(authHeader, "Bearer ") {
				writeAuthError(w, http.StatusUnauthorized, "MISSING_BEARER_TOKEN", "Missing Bearer access token")
				return
			}
			rawToken := strings.TrimSpace(strings.TrimPrefix(authHeader, "Bearer "))
			if rawToken == "" {
				writeAuthError(w, http.StatusUnauthorized, "EMPTY_BEARER_TOKEN", "Empty Bearer access token")
				return
			}

			identity, err := verifier.VerifyToken(r.Context(), rawToken)
			if err != nil {
				writeAuthError(w, http.StatusUnauthorized, "INVALID_IAM_TOKEN", "IAM RS256 token verification failed")
				return
			}

			// Block X-Tenant-Id header spoofing: tenant context MUST derive strictly from verified IAM JWT.
			if spoofedTenant := strings.TrimSpace(r.Header.Get("X-Tenant-Id")); spoofedTenant != "" {
				if !strings.EqualFold(spoofedTenant, identity.TenantID.String()) {
					writeAuthError(w, http.StatusForbidden, "TENANT_SPOOFING_FORBIDDEN", "Cross-tenant X-Tenant-Id spoofing is strictly forbidden")
					return
				}
			}

			// Enforce GROUP_HQ_SUPERVISORY_VIEW strictly read-only (prohibits model write & billed inference calls).
			if identity.IsHQSupervisory && isWriteMethod(r.Method) {
				writeAuthError(w, http.StatusForbidden, "HQ_SUPERVISORY_READ_ONLY", "GROUP_HQ_SUPERVISORY_VIEW sessions are strictly read-only and cannot invoke model writes or billed inference")
				return
			}

			traceID := strings.TrimSpace(r.Header.Get("X-Trace-Id"))
			if traceID == "" {
				traceID = uuid.NewString()
			}
			identity.TraceID = traceID
			w.Header().Set("X-Trace-Id", traceID)

			next.ServeHTTP(w, r.WithContext(WithIdentity(r.Context(), identity)))
		})
	}
}

// InjectForwardHeaders strips spoofable client identity headers and stamps verified IAM context headers
// for the downstream M3 Model Gateway control plane.
func InjectForwardHeaders(header http.Header, identity Identity) {
	header.Del("X-Tenant-Id")
	header.Del("X-User-Id")
	header.Del("X-Tenant-Code")
	header.Del("X-Tenant-Type")
	header.Del("X-Session-Id")
	header.Del("X-IAM-JTI")
	header.Del("X-Forwarded-By")

	header.Set("X-Tenant-Id", identity.TenantID.String())
	header.Set("X-User-Id", identity.UserID.String())
	if identity.TenantCode != "" {
		header.Set("X-Tenant-Code", identity.TenantCode)
	}
	if identity.TenantType != "" {
		header.Set("X-Tenant-Type", identity.TenantType)
	}
	if identity.SessionID != uuid.Nil {
		header.Set("X-Session-Id", identity.SessionID.String())
	}
	if identity.JTI != "" {
		header.Set("X-IAM-JTI", identity.JTI)
	}
	if identity.TraceID != "" {
		header.Set("X-Trace-Id", identity.TraceID)
	}
	header.Set("X-Forwarded-By", "eaop-modelgate-proxy")
}

func isWriteMethod(method string) bool {
	switch method {
	case http.MethodGet, http.MethodHead, http.MethodOptions:
		return false
	default:
		return true
	}
}

func writeAuthError(w http.ResponseWriter, status int, code, message string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(map[string]any{
		"error": map[string]any{
			"code":    code,
			"message": message,
		},
	})
}
