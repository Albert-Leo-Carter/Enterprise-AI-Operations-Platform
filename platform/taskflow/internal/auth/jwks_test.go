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
	"testing"
	"time"

	"github.com/google/uuid"
)

func signTestRS256JWT(t *testing.T, priv *rsa.PrivateKey, header map[string]any, payload map[string]any) string {
	t.Helper()
	hBytes, err := json.Marshal(header)
	if err != nil {
		t.Fatal(err)
	}
	pBytes, err := json.Marshal(payload)
	if err != nil {
		t.Fatal(err)
	}
	hEnc := base64.RawURLEncoding.EncodeToString(hBytes)
	pEnc := base64.RawURLEncoding.EncodeToString(pBytes)
	signingInput := hEnc + "." + pEnc
	digest := sha256.Sum256([]byte(signingInput))
	sig, err := rsa.SignPKCS1v15(rand.Reader, priv, crypto.SHA256, digest[:])
	if err != nil {
		t.Fatal(err)
	}
	return signingInput + "." + base64.RawURLEncoding.EncodeToString(sig)
}

func TestRS256JWKSVerificationAndMiddleware(t *testing.T) {
	priv, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatalf("generate RSA key: %v", err)
	}
	kid := "eaop-iam-key-1"
	jwks := JWKSet{Keys: []JWK{PublicKeyToJWK(kid, &priv.PublicKey)}}

	// Serve JWKS from a mock platform/iam /.well-known/jwks.json endpoint.
	jwksSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(jwks)
	}))
	defer jwksSrv.Close()

	verifier := NewVerifier(jwksSrv.URL, "https://iam.eaop.internal", "taskflow", time.Minute)

	tenantID := uuid.New()
	otherTenantID := uuid.New()
	userID := uuid.New()
	now := time.Now()

	validToken := signTestRS256JWT(t, priv,
		map[string]any{"alg": "RS256", "typ": "JWT", "kid": kid},
		map[string]any{
			"iss":   "https://iam.eaop.internal",
			"sub":   userID.String(),
			"aud":   []string{"taskflow", "eaop_console"},
			"tid":   tenantID.String(),
			"tcode": "SUB_A",
			"ttype": "SUBSIDIARY",
			"sid":   uuid.NewString(),
			"jti":   uuid.NewString(),
			"ver":   1,
			"roles": []string{"TENANT_ADMIN"},
			"iat":   now.Unix(),
			"exp":   now.Add(5 * time.Minute).Unix(),
		},
	)

	id, err := verifier.VerifyToken(context.Background(), validToken)
	if err != nil {
		t.Fatalf("expected valid RS256 token to verify, got: %v", err)
	}
	if id.TenantID != tenantID || id.UserID != userID || id.IsHQSupervisory {
		t.Fatalf("unexpected identity: %+v", id)
	}

	// Reject alg=none downgrade attack.
	algNoneToken := signTestRS256JWT(t, priv,
		map[string]any{"alg": "none", "typ": "JWT", "kid": kid},
		map[string]any{"iss": "https://iam.eaop.internal", "sub": userID.String(), "aud": "taskflow", "tid": tenantID.String(), "jti": "1", "exp": now.Add(time.Minute).Unix()},
	)
	if _, err := verifier.VerifyToken(context.Background(), algNoneToken); err == nil {
		t.Fatal("expected alg=none token to be rejected")
	}

	// Middleware tests: X-Tenant-Id spoofing & HQ supervisory read-only.
	okHandler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	})
	mw := Middleware(verifier)(okHandler)

	// 1. X-Tenant-Id spoofing -> 403 Forbidden.
	reqSpoof := httptest.NewRequest(http.MethodGet, "/api/v1/taskflow/jobs", nil)
	reqSpoof.Header.Set("Authorization", "Bearer "+validToken)
	reqSpoof.Header.Set("X-Tenant-Id", otherTenantID.String())
	recSpoof := httptest.NewRecorder()
	mw.ServeHTTP(recSpoof, reqSpoof)
	if recSpoof.Code != http.StatusForbidden {
		t.Fatalf("expected 403 on X-Tenant-Id spoofing, got %d", recSpoof.Code)
	}

	// 2. HQ supervisory token: GET allowed (200), POST/PATCH blocked (403).
	hqToken := signTestRS256JWT(t, priv,
		map[string]any{"alg": "RS256", "typ": "JWT", "kid": kid},
		map[string]any{
			"iss":   "https://iam.eaop.internal",
			"sub":   userID.String(),
			"aud":   "taskflow",
			"tid":   tenantID.String(),
			"tcode": "HQ",
			"ttype": "HQ",
			"sid":   uuid.NewString(),
			"jti":   uuid.NewString(),
			"ver":   1,
			"roles": []string{RoleHQSupervisoryView},
			"iat":   now.Unix(),
			"exp":   now.Add(5 * time.Minute).Unix(),
		},
	)

	reqHQGet := httptest.NewRequest(http.MethodGet, "/api/v1/taskflow/jobs", nil)
	reqHQGet.Header.Set("Authorization", "Bearer "+hqToken)
	recHQGet := httptest.NewRecorder()
	mw.ServeHTTP(recHQGet, reqHQGet)
	if recHQGet.Code != http.StatusOK {
		t.Fatalf("expected 200 for HQ supervisory GET, got %d", recHQGet.Code)
	}

	reqHQPost := httptest.NewRequest(http.MethodPost, "/api/v1/taskflow/jobs", nil)
	reqHQPost.Header.Set("Authorization", "Bearer "+hqToken)
	recHQPost := httptest.NewRecorder()
	mw.ServeHTTP(recHQPost, reqHQPost)
	if recHQPost.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for HQ supervisory POST, got %d", recHQPost.Code)
	}
}
