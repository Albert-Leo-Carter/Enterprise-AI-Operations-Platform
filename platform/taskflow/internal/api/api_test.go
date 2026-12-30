package api

import (
	"bytes"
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

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/auth"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/coordinator"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/executor"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/security"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/store"
)

func makeTestJWT(t *testing.T, priv *rsa.PrivateKey, kid string, tenantID, userID uuid.UUID, roles []string) string {
	t.Helper()
	now := time.Now()
	hdr, _ := json.Marshal(map[string]any{"alg": "RS256", "typ": "JWT", "kid": kid})
	pay, _ := json.Marshal(map[string]any{
		"iss":   "https://iam.eaop.internal",
		"sub":   userID.String(),
		"aud":   "taskflow",
		"tid":   tenantID.String(),
		"tcode": "TENANT_A",
		"ttype": "SUBSIDIARY",
		"sid":   uuid.NewString(),
		"jti":   uuid.NewString(),
		"ver":   1,
		"roles": roles,
		"iat":   now.Unix(),
		"exp":   now.Add(10 * time.Minute).Unix(),
	})
	signingInput := base64.RawURLEncoding.EncodeToString(hdr) + "." + base64.RawURLEncoding.EncodeToString(pay)
	digest := sha256.Sum256([]byte(signingInput))
	sig, err := rsa.SignPKCS1v15(rand.Reader, priv, crypto.SHA256, digest[:])
	if err != nil {
		t.Fatal(err)
	}
	return signingInput + "." + base64.RawURLEncoding.EncodeToString(sig)
}

func TestTaskFlowAPIIdempotencySSRFHQAndDLQ(t *testing.T) {
	priv, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	kid := "tf-test-kid"
	verifier, err := auth.NewStaticVerifier("https://iam.eaop.internal", "taskflow", auth.JWKSet{
		Keys: []auth.JWK{auth.PublicKeyToJWK(kid, &priv.PublicKey)},
	})
	if err != nil {
		t.Fatal(err)
	}

	st := store.NewMemoryStore()
	coord, err := coordinator.NewRedisCoordinator("", "eaop:taskflow:", false)
	if err != nil {
		t.Fatal(err)
	}
	ssrfGuard := security.NewSSRFGuard()
	pool := executor.NewWorkerPool(st, coord, executor.NewSafeExecutor(ssrfGuard, 4096), nil, "api-test", 2, 32, 15, 10, 5)
	pool.Start()
	defer pool.Stop()

	router := NewRouter(&Handler{
		Store:       st,
		Coordinator: coord,
		Pool:        pool,
		SSRFGuard:   ssrfGuard,
	}, verifier)

	tenantA := uuid.New()
	tenantB := uuid.New()
	userA := uuid.New()
	userHQ := uuid.New()

	tokenA := makeTestJWT(t, priv, kid, tenantA, userA, []string{"TENANT_ADMIN"})
	tokenHQ := makeTestJWT(t, priv, kid, tenantB, userHQ, []string{auth.RoleHQSupervisoryView})

	// 1. Health & Metrics endpoints.
	for _, path := range []string{"/health/live", "/health/ready", "/metrics"} {
		rec := httptest.NewRecorder()
		router.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, path, nil))
		if rec.Code != http.StatusOK {
			t.Fatalf("GET %s = %d, want 200", path, rec.Code)
		}
	}

	// 2. SSRF protection on job creation: 169.254.169.254 must be blocked (400).
	ssrfBody := `{"name":"evil-meta","schedule_type":"ONCE","executor_type":"HTTP_WEBHOOK","target_url":"http://169.254.169.254/latest/meta-data/"}`
	reqSSRF := httptest.NewRequest(http.MethodPost, "/api/v1/taskflow/jobs", bytes.NewBufferString(ssrfBody))
	reqSSRF.Header.Set("Authorization", "Bearer "+tokenA)
	recSSRF := httptest.NewRecorder()
	router.ServeHTTP(recSSRF, reqSSRF)
	if recSSRF.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 on SSRF target_url, got %d (%s)", recSSRF.Code, recSSRF.Body.String())
	}

	// 3. Create valid CRON NOOP job.
	jobBody := `{"name":"nightly-reconcile","schedule_type":"CRON","cron_expr":"0 2 * * *","executor_type":"NOOP","max_retries":2}`
	reqJob := httptest.NewRequest(http.MethodPost, "/api/v1/taskflow/jobs", bytes.NewBufferString(jobBody))
	reqJob.Header.Set("Authorization", "Bearer "+tokenA)
	recJob := httptest.NewRecorder()
	router.ServeHTTP(recJob, reqJob)
	if recJob.Code != http.StatusCreated {
		t.Fatalf("expected 201 on job create, got %d (%s)", recJob.Code, recJob.Body.String())
	}
	var jobResp struct {
		Data model.Job `json:"data"`
	}
	if err := json.Unmarshal(recJob.Body.Bytes(), &jobResp); err != nil {
		t.Fatal(err)
	}

	// 4. Dispatch run with Idempotency-Key -> 202 Accepted.
	runBody1 := `{"job_id":"` + jobResp.Data.ID.String() + `","trigger_type":"MANUAL","payload":{"batch":"2026-12-30"}}`
	reqRun1 := httptest.NewRequest(http.MethodPost, "/api/v1/taskflow/runs", bytes.NewBufferString(runBody1))
	reqRun1.Header.Set("Authorization", "Bearer "+tokenA)
	reqRun1.Header.Set("Idempotency-Key", "idem-dispatch-001")
	recRun1 := httptest.NewRecorder()
	router.ServeHTTP(recRun1, reqRun1)
	if recRun1.Code != http.StatusAccepted {
		t.Fatalf("expected 202 on first run dispatch, got %d (%s)", recRun1.Code, recRun1.Body.String())
	}

	// 5. Replay same Idempotency-Key + same payload -> 200 OK + X-Idempotency-Replayed: true.
	reqRun2 := httptest.NewRequest(http.MethodPost, "/api/v1/taskflow/runs", bytes.NewBufferString(runBody1))
	reqRun2.Header.Set("Authorization", "Bearer "+tokenA)
	reqRun2.Header.Set("Idempotency-Key", "idem-dispatch-001")
	recRun2 := httptest.NewRecorder()
	router.ServeHTTP(recRun2, reqRun2)
	if recRun2.Code != http.StatusOK || recRun2.Header().Get("X-Idempotency-Replayed") != "true" {
		t.Fatalf("expected 200 replay, got %d (header=%q)", recRun2.Code, recRun2.Header().Get("X-Idempotency-Replayed"))
	}

	// 6. Reuse same Idempotency-Key with DIFFERENT payload -> 409 Conflict.
	runBodyDiff := `{"job_id":"` + jobResp.Data.ID.String() + `","trigger_type":"MANUAL","payload":{"batch":"2026-12-31"}}`
	reqRunConflict := httptest.NewRequest(http.MethodPost, "/api/v1/taskflow/runs", bytes.NewBufferString(runBodyDiff))
	reqRunConflict.Header.Set("Authorization", "Bearer "+tokenA)
	reqRunConflict.Header.Set("Idempotency-Key", "idem-dispatch-001")
	recRunConflict := httptest.NewRecorder()
	router.ServeHTTP(recRunConflict, reqRunConflict)
	if recRunConflict.Code != http.StatusConflict {
		t.Fatalf("expected 409 Conflict on different payload with same Idempotency-Key, got %d", recRunConflict.Code)
	}

	// 7. HQ supervisory read-only: can GET jobs across tenants (200), cannot POST/PATCH (403).
	reqHQList := httptest.NewRequest(http.MethodGet, "/api/v1/taskflow/jobs", nil)
	reqHQList.Header.Set("Authorization", "Bearer "+tokenHQ)
	recHQList := httptest.NewRecorder()
	router.ServeHTTP(recHQList, reqHQList)
	if recHQList.Code != http.StatusOK {
		t.Fatalf("expected 200 for HQ GET /jobs, got %d", recHQList.Code)
	}
	var listResp struct {
		Count int `json:"count"`
	}
	_ = json.Unmarshal(recHQList.Body.Bytes(), &listResp)
	if listResp.Count != 1 {
		t.Fatalf("expected HQ supervisory view to see 1 cross-tenant job, got %d", listResp.Count)
	}

	reqHQWrite := httptest.NewRequest(http.MethodPatch, "/api/v1/taskflow/jobs/"+jobResp.Data.ID.String(), bytes.NewBufferString(`{"enabled":false}`))
	reqHQWrite.Header.Set("Authorization", "Bearer "+tokenHQ)
	recHQWrite := httptest.NewRecorder()
	router.ServeHTTP(recHQWrite, reqHQWrite)
	if recHQWrite.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for HQ PATCH /jobs, got %d", recHQWrite.Code)
	}

	// 8. Seed a dead-letter entry and verify safe single redrive + double-redrive 409.
	scopeA := store.RLSScope{TenantID: tenantA}
	deadRunRes, _ := st.CreateRunIdempotent(context.Background(), scopeA, model.Run{
		JobID:       jobResp.Data.ID,
		TriggerType: model.TriggerTypeManual,
		CreatedBy:   userA,
	})
	_, _ = st.MarkRunRunning(context.Background(), scopeA, deadRunRes.Run.ID, 1, "w1", 1, "trace-1")
	_, dlqItem, err := st.MoveRunToDLQ(context.Background(), scopeA, deadRunRes.Run.ID, 1, "exhausted", userA, "trace-1")
	if err != nil {
		t.Fatalf("seed DLQ: %v", err)
	}

	reqRedrive1 := httptest.NewRequest(http.MethodPost, "/api/v1/taskflow/dlq/"+dlqItem.ID.String()+"/redrive", bytes.NewBufferString(`{"reason":"upstream fixed"}`))
	reqRedrive1.Header.Set("Authorization", "Bearer "+tokenA)
	recRedrive1 := httptest.NewRecorder()
	router.ServeHTTP(recRedrive1, reqRedrive1)
	if recRedrive1.Code != http.StatusAccepted {
		t.Fatalf("expected 202 on first DLQ redrive, got %d (%s)", recRedrive1.Code, recRedrive1.Body.String())
	}

	reqRedrive2 := httptest.NewRequest(http.MethodPost, "/api/v1/taskflow/dlq/"+dlqItem.ID.String()+"/redrive", bytes.NewBufferString(`{"reason":"duplicate"}`))
	reqRedrive2.Header.Set("Authorization", "Bearer "+tokenA)
	recRedrive2 := httptest.NewRecorder()
	router.ServeHTTP(recRedrive2, reqRedrive2)
	if recRedrive2.Code != http.StatusConflict {
		t.Fatalf("expected 409 on duplicate DLQ redrive, got %d", recRedrive2.Code)
	}
}

func TestHealthReadyReturns503WhenRedisFailClosedUnreachable(t *testing.T) {
	st := store.NewMemoryStore()
	coord, err := coordinator.NewRedisCoordinator("redis://127.0.0.1:1/0", "eaop:taskflow:", true)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = coord.Close() }()

	verifier := auth.NewVerifier("", "https://iam.eaop.internal", "taskflow", time.Minute)
	router := NewRouter(&Handler{
		Store:       st,
		Coordinator: coord,
		SSRFGuard:   security.NewSSRFGuard(),
	}, verifier)

	rec := httptest.NewRecorder()
	router.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/health/ready", nil))
	if rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503 on /health/ready when Redis unreachable, got %d (%s)", rec.Code, rec.Body.String())
	}
}
