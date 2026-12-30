package auth

import (
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"math/big"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/google/uuid"
)

func generateTestRSAKey(t *testing.T) (*rsa.PrivateKey, JWK) {
	t.Helper()
	priv, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatalf("generate RSA key: %v", err)
	}
	jwk := JWK{
		Kty: "RSA",
		Use: "sig",
		Alg: "RS256",
		Kid: "test-kid-1",
		N:   base64.RawURLEncoding.EncodeToString(priv.PublicKey.N.Bytes()),
		E:   base64.RawURLEncoding.EncodeToString(big.NewInt(int64(priv.PublicKey.E)).Bytes()),
	}
	return priv, jwk
}

func signTestRS256JWT(t *testing.T, priv *rsa.PrivateKey, alg, kid string, claims map[string]any) string {
	t.Helper()
	hdrBytes, _ := json.Marshal(map[string]any{"alg": alg, "kid": kid, "typ": "JWT"})
	payBytes, _ := json.Marshal(claims)
	signingInput := base64.RawURLEncoding.EncodeToString(hdrBytes) + "." + base64.RawURLEncoding.EncodeToString(payBytes)
	digest := sha256.Sum256([]byte(signingInput))
	sig, err := rsa.SignPKCS1v15(rand.Reader, priv, crypto.SHA256, digest[:])
	if err != nil {
		t.Fatalf("sign RS256: %v", err)
	}
	return signingInput + "." + base64.RawURLEncoding.EncodeToString(sig)
}

func TestJWKSVerifierRS256SpoofingAndHQReadOnly(t *testing.T) {
	priv, jwk := generateTestRSAKey(t)
	jwksSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewEncoder(w).Encode(JWKS{Keys: []JWK{jwk}})
	}))
	defer jwksSrv.Close()

	verifier := NewJWKSVerifier(jwksSrv.URL, "eaop-iam", "eaop-datasync", 60*time.Second, 0)
	tenantID := uuid.New()
	otherTenantID := uuid.New()
	userID := uuid.New()
	now := time.Now().Unix()

	baseClaims := map[string]any{
		"iss":   "eaop-iam",
		"sub":   userID.String(),
		"aud":   []string{"eaop-datasync"},
		"tid":   tenantID.String(),
		"tcode": "SUB-A",
		"ttype": "SUBSIDIARY",
		"sid":   uuid.NewString(),
		"jti":   uuid.NewString(),
		"ver":   1,
		"roles": []string{"DATA_ENGINEER"},
		"iat":   now - 10,
		"exp":   now + 600,
	}

	validTok := signTestRS256JWT(t, priv, "RS256", "test-kid-1", baseClaims)

	// 1. Valid request succeeds.
	req := httptest.NewRequest(http.MethodPost, "/api/v1/datasync/connectors", nil)
	req.Header.Set("Authorization", "Bearer "+validTok)
	id, status, err := verifier.ValidateRequestAuth(req)
	if err != nil || status != http.StatusOK || id.TenantID != tenantID {
		t.Fatalf("expected valid auth, got status=%d id=%+v err=%v", status, id, err)
	}

	// 2. X-Tenant-Id spoofing MUST be blocked with 403.
	spoofReq := httptest.NewRequest(http.MethodGet, "/api/v1/datasync/connectors", nil)
	spoofReq.Header.Set("Authorization", "Bearer "+validTok)
	spoofReq.Header.Set("X-Tenant-Id", otherTenantID.String())
	_, status, err = verifier.ValidateRequestAuth(spoofReq)
	if status != http.StatusForbidden || !errors.Is(err, ErrTenantSpoofing) {
		t.Fatalf("expected 403 ErrTenantSpoofing, got status=%d err=%v", status, err)
	}

	// 3. Non-RS256 alg MUST be rejected with 401.
	badAlgTok := signTestRS256JWT(t, priv, "HS256", "test-kid-1", baseClaims)
	badAlgReq := httptest.NewRequest(http.MethodGet, "/api/v1/datasync/connectors", nil)
	badAlgReq.Header.Set("Authorization", "Bearer "+badAlgTok)
	_, status, err = verifier.ValidateRequestAuth(badAlgReq)
	if status != http.StatusUnauthorized || err == nil {
		t.Fatalf("expected 401 for HS256 alg, got status=%d err=%v", status, err)
	}

	// 4. GROUP_HQ_SUPERVISORY_VIEW allows GET and blocks all write methods with 403.
	hqClaims := map[string]any{
		"iss":   "eaop-iam",
		"sub":   userID.String(),
		"aud":   "eaop-datasync",
		"tid":   tenantID.String(),
		"tcode": "HQ",
		"ttype": "HQ",
		"sid":   uuid.NewString(),
		"jti":   uuid.NewString(),
		"ver":   1,
		"roles": []string{RoleHQSupervisoryView},
		"iat":   now - 10,
		"exp":   now + 600,
	}
	hqTok := signTestRS256JWT(t, priv, "RS256", "test-kid-1", hqClaims)

	hqGet := httptest.NewRequest(http.MethodGet, "/api/v1/datasync/connectors", nil)
	hqGet.Header.Set("Authorization", "Bearer "+hqTok)
	hqID, status, err := verifier.ValidateRequestAuth(hqGet)
	if err != nil || status != http.StatusOK || !hqID.IsHQSupervisory {
		t.Fatalf("expected HQ GET allowed, got status=%d isHQ=%v err=%v", status, hqID.IsHQSupervisory, err)
	}

	for _, writeMethod := range []string{http.MethodPost, http.MethodPut, http.MethodPatch, http.MethodDelete} {
		hqWrite := httptest.NewRequest(writeMethod, "/api/v1/datasync/connectors", nil)
		hqWrite.Header.Set("Authorization", "Bearer "+hqTok)
		_, status, err = verifier.ValidateRequestAuth(hqWrite)
		if status != http.StatusForbidden || !errors.Is(err, ErrHQReadOnlyBlocked) {
			t.Fatalf("expected 403 ErrHQReadOnlyBlocked for HQ %s, got status=%d err=%v", writeMethod, status, err)
		}
	}
}
