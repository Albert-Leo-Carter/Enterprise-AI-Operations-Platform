package api

import (
	"bytes"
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
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/auth"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/config"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/connector"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/lock"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/metrics"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/security"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/store"
)

type testHarness struct {
	server   *Server
	store    *store.MemoryStore
	locker   *lock.MemoryLocker
	privKey  *rsa.PrivateKey
	verifier *auth.JWKSVerifier
}

func newTestHarness(t *testing.T) *testHarness {
	t.Helper()
	priv, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatalf("generate RSA key: %v", err)
	}
	jwk := auth.JWK{
		Kty: "RSA",
		Use: "sig",
		Alg: "RS256",
		Kid: "api-test-kid",
		N:   base64.RawURLEncoding.EncodeToString(priv.PublicKey.N.Bytes()),
		E:   base64.RawURLEncoding.EncodeToString(big.NewInt(int64(priv.PublicKey.E)).Bytes()),
	}
	verifier := auth.NewJWKSVerifier("", "eaop-iam", "eaop-datasync", 5*time.Minute, 0)
	if err := verifier.LoadJWKS(auth.JWKS{Keys: []auth.JWK{jwk}}); err != nil {
		t.Fatalf("load JWKS: %v", err)
	}

	cfg := config.Config{
		ServiceName:            "eaop-datasync-api",
		AppEnv:                 "production", // strict non-dev rules!
		RedisKeyPrefix:         "eaop:datasync:",
		RedisLockTTL:           30 * time.Second,
		RedisFailClosed:        true,
		DefaultMaxPayloadBytes: 10 * 1024 * 1024,
		DefaultTimeout:         30 * time.Second,
	}
	st := store.NewMemoryStore()
	lk := lock.NewMemoryLocker()
	guard := security.NewSSRFGuard(false)
	reg := connector.NewDefaultRegistry(guard)
	cipher := security.NewDevEphemeralCipher("unit-test-secret-key")
	m := metrics.NewRegistry()

	srv := NewServer(cfg, st, lk, verifier, reg, cipher, m, nil)
	return &testHarness{
		server:   srv,
		store:    st,
		locker:   lk,
		privKey:  priv,
		verifier: verifier,
	}
}

func (h *testHarness) token(t *testing.T, tenantID, userID uuid.UUID, roles []string) string {
	t.Helper()
	now := time.Now().Unix()
	hdrBytes, _ := json.Marshal(map[string]any{"alg": "RS256", "kid": "api-test-kid", "typ": "JWT"})
	payBytes, _ := json.Marshal(map[string]any{
		"iss":   "eaop-iam",
		"sub":   userID.String(),
		"aud":   []string{"eaop-datasync"},
		"tid":   tenantID.String(),
		"tcode": "TENANT-1",
		"ttype": "SUBSIDIARY",
		"sid":   uuid.NewString(),
		"jti":   uuid.NewString(),
		"ver":   1,
		"roles": roles,
		"iat":   now - 5,
		"exp":   now + 600,
	})
	signingInput := base64.RawURLEncoding.EncodeToString(hdrBytes) + "." + base64.RawURLEncoding.EncodeToString(payBytes)
	digest := sha256.Sum256([]byte(signingInput))
	sig, err := rsa.SignPKCS1v15(rand.Reader, h.privKey, crypto.SHA256, digest[:])
	if err != nil {
		t.Fatalf("sign token: %v", err)
	}
	return signingInput + "." + base64.RawURLEncoding.EncodeToString(sig)
}

func (h *testHarness) doJSON(t *testing.T, method, path, tok string, headers map[string]string, body any) *httptest.ResponseRecorder {
	t.Helper()
	var buf bytes.Buffer
	if body != nil {
		if err := json.NewEncoder(&buf).Encode(body); err != nil {
			t.Fatalf("encode request: %v", err)
		}
	}
	req := httptest.NewRequest(method, path, &buf)
	req.Header.Set("Content-Type", "application/json")
	if tok != "" {
		req.Header.Set("Authorization", "Bearer "+tok)
	}
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	rec := httptest.NewRecorder()
	h.server.ServeHTTP(rec, req)
	return rec
}

func TestHealthProbesAndMetrics(t *testing.T) {
	h := newTestHarness(t)

	// /health/live -> 200
	rec := h.doJSON(t, http.MethodGet, "/health/live", "", nil, nil)
	if rec.Code != http.StatusOK {
		t.Fatalf("expected /health/live 200, got %d", rec.Code)
	}

	// /health/ready -> 200 when both PG & Redis healthy
	rec = h.doJSON(t, http.MethodGet, "/health/ready", "", nil, nil)
	if rec.Code != http.StatusOK {
		t.Fatalf("expected /health/ready 200, got %d", rec.Code)
	}

	// /health/ready -> 503 when Redis fails
	h.locker.SetFailError(errors.New("redis connection refused"))
	rec = h.doJSON(t, http.MethodGet, "/health/ready", "", nil, nil)
	if rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected /health/ready 503 on Redis outage, got %d", rec.Code)
	}
	h.locker.SetFailError(nil)

	// /metrics -> 200 Prometheus text
	rec = h.doJSON(t, http.MethodGet, "/metrics", "", nil, nil)
	if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), "eaop_datasync_http_requests_total") {
		t.Fatalf("expected Prometheus metrics, got %d body=%s", rec.Code, rec.Body.String())
	}
}

func TestConnectorSecurityGuardsAndHQReadOnly(t *testing.T) {
	h := newTestHarness(t)
	tenantA := uuid.New()
	tenantB := uuid.New()
	userA := uuid.New()
	tokA := h.token(t, tenantA, userA, []string{"DATA_ENGINEER"})
	hqTok := h.token(t, tenantA, uuid.New(), []string{auth.RoleHQSupervisoryView})

	// 1. SSRF private/metadata endpoint blocked with 422.
	rec := h.doJSON(t, http.MethodPost, "/api/v1/datasync/connectors", tokA, nil, map[string]any{
		"name":     "imds-ssrf",
		"protocol": "HTTP_REST",
		"endpoint": "http://169.254.169.254/latest/meta-data/",
	})
	if rec.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422 for SSRF endpoint, got %d body=%s", rec.Code, rec.Body.String())
	}

	// 2. SFTP without SHA256 host key fingerprint blocked with 422 in non-dev.
	rec = h.doJSON(t, http.MethodPost, "/api/v1/datasync/connectors", tokA, nil, map[string]any{
		"name":     "sftp-unpinned",
		"protocol": "SFTP",
		"endpoint": "93.184.216.34:22",
	})
	if rec.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422 for unpinned SFTP, got %d body=%s", rec.Code, rec.Body.String())
	}

	// 3. X-Tenant-Id spoofing blocked with 403.
	rec = h.doJSON(t, http.MethodGet, "/api/v1/datasync/connectors", tokA, map[string]string{
		"X-Tenant-Id": tenantB.String(),
	}, nil)
	if rec.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for X-Tenant-Id spoofing, got %d", rec.Code)
	}

	// 4. Create valid MOCK connector as Tenant A.
	rec = h.doJSON(t, http.MethodPost, "/api/v1/datasync/connectors", tokA, nil, map[string]any{
		"name":        "mock-erp",
		"protocol":    "MOCK",
		"endpoint":    "mock://erp",
		"credentials": map[string]string{"api_key": "top-secret-123"},
		"config":      map[string]any{"record_count": 5},
	})
	if rec.Code != http.StatusCreated {
		t.Fatalf("expected 201 for mock connector, got %d body=%s", rec.Code, rec.Body.String())
	}
	if strings.Contains(rec.Body.String(), "top-secret-123") {
		t.Fatalf("response must never leak plaintext credentials")
	}

	// 5. HQ supervisory view can GET connectors (200) and is blocked on POST (403).
	rec = h.doJSON(t, http.MethodGet, "/api/v1/datasync/connectors", hqTok, nil, nil)
	if rec.Code != http.StatusOK {
		t.Fatalf("expected HQ GET 200, got %d", rec.Code)
	}
	rec = h.doJSON(t, http.MethodPost, "/api/v1/datasync/connectors", hqTok, nil, map[string]any{
		"name":     "hq-write-attempt",
		"protocol": "MOCK",
		"endpoint": "mock://forbidden",
	})
	if rec.Code != http.StatusForbidden {
		t.Fatalf("expected HQ POST 403, got %d", rec.Code)
	}
}

func TestSyncRunIdempotencyCheckpoint413AndFailClosed503(t *testing.T) {
	h := newTestHarness(t)
	tenantA := uuid.New()
	userA := uuid.New()
	tokA := h.token(t, tenantA, userA, []string{"DATA_ENGINEER"})

	// Create mock connector with 10 records.
	rec := h.doJSON(t, http.MethodPost, "/api/v1/datasync/connectors", tokA, nil, map[string]any{
		"name":     "mock-ledger",
		"protocol": "MOCK",
		"endpoint": "mock://ledger",
		"config":   map[string]any{"record_count": 10},
	})
	if rec.Code != http.StatusCreated {
		t.Fatalf("create connector failed: %d %s", rec.Code, rec.Body.String())
	}
	var conn model.Connector
	_ = json.Unmarshal(rec.Body.Bytes(), &conn)

	// Create pipeline with exact decimal tracking on "amount".
	rec = h.doJSON(t, http.MethodPost, "/api/v1/datasync/pipelines", tokA, nil, map[string]any{
		"name":                "ledger-sync",
		"source_connector_id": conn.ID,
		"max_concurrency":     4,
		"channel_buffer_size": 4,
		"batch_size":          3,
		"max_payload_bytes":   1048576,
		"timeout_seconds":     30,
		"checkpoint_field":    "cursor",
		"decimal_fields":      []string{"amount"},
	})
	if rec.Code != http.StatusCreated {
		t.Fatalf("create pipeline failed: %d %s", rec.Code, rec.Body.String())
	}
	var pipe model.Pipeline
	_ = json.Unmarshal(rec.Body.Bytes(), &pipe)

	// 1. Trigger Run #1 with Idempotency-Key.
	runPath := "/api/v1/datasync/pipelines/" + pipe.ID.String() + "/runs"
	rec = h.doJSON(t, http.MethodPost, runPath, tokA, map[string]string{
		"Idempotency-Key": "idem-run-001",
	}, map[string]any{})
	if rec.Code != http.StatusOK {
		t.Fatalf("run 1 failed: %d %s", rec.Code, rec.Body.String())
	}
	var run1 model.SyncRun
	_ = json.Unmarshal(rec.Body.Bytes(), &run1)
	if run1.RecordsProcessed != 10 || run1.EndCursor != "cur-000010" || run1.DecimalChecksum != "100000000000000000.000010" {
		t.Fatalf("unexpected run1 result: %+v", run1)
	}

	// 2. Idempotent replay with same key & same payload -> 200 + X-Idempotent-Replay: true.
	rec = h.doJSON(t, http.MethodPost, runPath, tokA, map[string]string{
		"Idempotency-Key": "idem-run-001",
	}, map[string]any{})
	if rec.Code != http.StatusOK || rec.Header().Get("X-Idempotent-Replay") != "true" {
		t.Fatalf("expected idempotent replay 200, got %d hdr=%q", rec.Code, rec.Header().Get("X-Idempotent-Replay"))
	}

	// 3. Reusing same Idempotency-Key with DIFFERENT payload -> 409 Conflict.
	rec = h.doJSON(t, http.MethodPost, runPath, tokA, map[string]string{
		"Idempotency-Key": "idem-run-001",
	}, map[string]any{"resume_from_checkpoint": "cur-000005"})
	if rec.Code != http.StatusConflict {
		t.Fatalf("expected 409 for idempotency payload mismatch, got %d body=%s", rec.Code, rec.Body.String())
	}

	// 4. Run #2 resumes from saved checkpoint cur-000010 -> ends at cur-000020!
	rec = h.doJSON(t, http.MethodPost, runPath, tokA, map[string]string{
		"Idempotency-Key": "idem-run-002",
	}, map[string]any{})
	if rec.Code != http.StatusOK {
		t.Fatalf("run 2 failed: %d %s", rec.Code, rec.Body.String())
	}
	var run2 model.SyncRun
	_ = json.Unmarshal(rec.Body.Bytes(), &run2)
	if run2.StartCursor != "cur-000010" || run2.EndCursor != "cur-000020" {
		t.Fatalf("expected checkpoint resume cur-000010 -> cur-000020, got %q -> %q", run2.StartCursor, run2.EndCursor)
	}

	// 5. Payload exceeding max_payload_bytes -> 413 Request Entity Too Large.
	rec = h.doJSON(t, http.MethodPost, runPath, tokA, map[string]string{
		"Idempotency-Key": "idem-run-413",
	}, map[string]any{"max_payload_bytes_override": 200})
	if rec.Code != http.StatusRequestEntityTooLarge {
		t.Fatalf("expected 413 for oversized stream, got %d body=%s", rec.Code, rec.Body.String())
	}

	// 6. Redis outage -> Fail-Closed 503 Service Unavailable.
	h.locker.SetFailError(errors.New("redis down"))
	rec = h.doJSON(t, http.MethodPost, runPath, tokA, map[string]string{
		"Idempotency-Key": "idem-run-503",
	}, map[string]any{})
	if rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503 Fail-Closed when Redis unavailable, got %d body=%s", rec.Code, rec.Body.String())
	}
}
