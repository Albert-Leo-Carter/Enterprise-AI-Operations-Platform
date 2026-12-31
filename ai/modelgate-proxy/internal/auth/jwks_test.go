package auth

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/google/uuid"
)

func signTestJWT(t *testing.T, priv *rsa.PrivateKey, alg, kid string, payload map[string]any) string {
	t.Helper()
	hdrBytes, _ := json.Marshal(map[string]string{"alg": alg, "typ": "JWT", "kid": kid})
	payBytes, _ := json.Marshal(payload)
	h := base64.RawURLEncoding.EncodeToString(hdrBytes)
	p := base64.RawURLEncoding.EncodeToString(payBytes)
	signingInput := h + "." + p
	digest := sha256.Sum256([]byte(signingInput))
	sig, err := rsa.SignPKCS1v15(rand.Reader, priv, crypto.SHA256, digest[:])
	if err != nil {
		t.Fatalf("sign JWT: %v", err)
	}
	return signingInput + "." + base64.RawURLEncoding.EncodeToString(sig)
}

func TestVerifierJWKSFetchAndConcurrentSingleFlight(t *testing.T) {
	priv, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatalf("generate RSA key: %v", err)
	}
	var fetchCount atomic.Int32
	jwksSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		fetchCount.Add(1)
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(JWKSet{Keys: []JWK{PublicKeyToJWK("kid-1", &priv.PublicKey)}})
	}))
	defer jwksSrv.Close()

	verifier := NewVerifier(jwksSrv.URL, "eaop-iam", "eaop-platform", 5*time.Minute)
	tenantID := uuid.New()
	userID := uuid.New()
	token := signTestJWT(t, priv, "RS256", "kid-1", map[string]any{
		"iss":   "eaop-iam",
		"aud":   "eaop-platform",
		"sub":   userID.String(),
		"tid":   tenantID.String(),
		"tcode": "SUB-01",
		"ttype": "SUBSIDIARY",
		"jti":   uuid.NewString(),
		"iat":   time.Now().Unix(),
		"exp":   time.Now().Add(10 * time.Minute).Unix(),
		"roles": []string{"AI_USER"},
	})

	// 16 concurrent verifications must share the single JWKS fetch without race.
	var wg sync.WaitGroup
	errCh := make(chan error, 16)
	for i := 0; i < 16; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			id, verifyErr := verifier.VerifyToken(context.Background(), token)
			if verifyErr != nil {
				errCh <- verifyErr
				return
			}
			if id.TenantID != tenantID || id.UserID != userID {
				errCh <- ErrUnauthorized
			}
		}()
	}
	wg.Wait()
	close(errCh)
	for e := range errCh {
		t.Fatalf("concurrent VerifyToken failed: %v", e)
	}
	if got := fetchCount.Load(); got != 1 {
		t.Fatalf("expected exactly 1 JWKS fetch via single-flight serialization, got %d", got)
	}
}

func TestVerifierRejectsBadAlgAndExpiredTokens(t *testing.T) {
	priv, _ := rsa.GenerateKey(rand.Reader, 2048)
	v, err := NewStaticVerifier("eaop-iam", "eaop-platform", JWKSet{Keys: []JWK{PublicKeyToJWK("k1", &priv.PublicKey)}})
	if err != nil {
		t.Fatalf("NewStaticVerifier: %v", err)
	}

	basePayload := map[string]any{
		"iss": "eaop-iam",
		"aud": "eaop-platform",
		"sub": uuid.NewString(),
		"tid": uuid.NewString(),
		"jti": uuid.NewString(),
		"iat": time.Now().Unix(),
		"exp": time.Now().Add(5 * time.Minute).Unix(),
	}
	hsToken := signTestJWT(t, priv, "HS256", "k1", basePayload)
	if _, err := v.VerifyToken(context.Background(), hsToken); err == nil {
		t.Fatal("expected HS256 token rejected")
	}

	expPayload := map[string]any{
		"iss": "eaop-iam",
		"aud": "eaop-platform",
		"sub": uuid.NewString(),
		"tid": uuid.NewString(),
		"jti": uuid.NewString(),
		"iat": time.Now().Add(-10 * time.Minute).Unix(),
		"exp": time.Now().Add(-1 * time.Minute).Unix(),
	}
	expToken := signTestJWT(t, priv, "RS256", "k1", expPayload)
	if _, err := v.VerifyToken(context.Background(), expToken); err == nil {
		t.Fatal("expected expired token rejected")
	}
}

func TestMiddlewareAntiTenantSpoofAndHQReadOnly(t *testing.T) {
	priv, _ := rsa.GenerateKey(rand.Reader, 2048)
	v, _ := NewStaticVerifier("eaop-iam", "eaop-platform", JWKSet{Keys: []JWK{PublicKeyToJWK("k1", &priv.PublicKey)}})

	tenantA := uuid.New()
	tenantB := uuid.New()
	userID := uuid.New()

	normalTok := signTestJWT(t, priv, "RS256", "k1", map[string]any{
		"iss":   "eaop-iam",
		"aud":   "eaop-platform",
		"sub":   userID.String(),
		"tid":   tenantA.String(),
		"jti":   uuid.NewString(),
		"iat":   time.Now().Unix(),
		"exp":   time.Now().Add(5 * time.Minute).Unix(),
		"roles": []string{"AI_USER"},
	})
	hqTok := signTestJWT(t, priv, "RS256", "k1", map[string]any{
		"iss":                       "eaop-iam",
		"aud":                       "eaop-platform",
		"sub":                       userID.String(),
		"tid":                       tenantA.String(),
		"jti":                       uuid.NewString(),
		"iat":                       time.Now().Unix(),
		"exp":                       time.Now().Add(5 * time.Minute).Unix(),
		"roles":                     []string{RoleHQSupervisoryView},
		"is_hq_supervisory_session": true,
	})

	handler := Middleware(v)(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		id, ok := FromContext(r.Context())
		if !ok {
			t.Fatal("expected identity in context")
		}
		fwd := http.Header{}
		fwd.Set("X-User-Id", "spoofed-user")
		InjectForwardHeaders(fwd, id)
		if fwd.Get("X-Tenant-Id") != tenantA.String() || fwd.Get("X-User-Id") != userID.String() {
			t.Fatalf("unexpected forwarded headers: %v", fwd)
		}
		w.WriteHeader(http.StatusOK)
	}))

	// 1. Spoofed X-Tenant-Id -> 403
	reqSpoof := httptest.NewRequest(http.MethodPost, "/api/v1/ai/chat/completions", nil)
	reqSpoof.Header.Set("Authorization", "Bearer "+normalTok)
	reqSpoof.Header.Set("X-Tenant-Id", tenantB.String())
	recSpoof := httptest.NewRecorder()
	handler.ServeHTTP(recSpoof, reqSpoof)
	if recSpoof.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for spoofed X-Tenant-Id, got %d", recSpoof.Code)
	}

	// 2. HQ Supervisory POST (billed inference) -> 403
	reqHQPost := httptest.NewRequest(http.MethodPost, "/api/v1/ai/chat/completions", nil)
	reqHQPost.Header.Set("Authorization", "Bearer "+hqTok)
	recHQPost := httptest.NewRecorder()
	handler.ServeHTTP(recHQPost, reqHQPost)
	if recHQPost.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for HQ supervisory POST, got %d", recHQPost.Code)
	}

	// 3. HQ Supervisory GET (read-only) -> 200
	reqHQGet := httptest.NewRequest(http.MethodGet, "/api/v1/ai/models", nil)
	reqHQGet.Header.Set("Authorization", "Bearer "+hqTok)
	recHQGet := httptest.NewRecorder()
	handler.ServeHTTP(recHQGet, reqHQGet)
	if recHQGet.Code != http.StatusOK {
		t.Fatalf("expected 200 for HQ supervisory GET, got %d", recHQGet.Code)
	}

	// 4. Normal user POST -> 200 with X-Trace-Id
	reqOK := httptest.NewRequest(http.MethodPost, "/api/v1/ai/chat/completions", nil)
	reqOK.Header.Set("Authorization", "Bearer "+normalTok)
	recOK := httptest.NewRecorder()
	handler.ServeHTTP(recOK, reqOK)
	if recOK.Code != http.StatusOK || recOK.Header().Get("X-Trace-Id") == "" {
		t.Fatalf("expected 200 and X-Trace-Id, got code=%d trace=%q", recOK.Code, recOK.Header().Get("X-Trace-Id"))
	}
}
