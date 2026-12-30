package store

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"strings"
	"testing"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/model"
)

func TestLivePG16ForceRLSHQReadOnlyAndAppendOnly(t *testing.T) {
	dsn := strings.TrimSpace(os.Getenv("TASKFLOW_PG16_TEST_APP_URL"))
	requireLive := os.Getenv("EAOP_REQUIRE_LIVE_PG16") == "1"
	if dsn == "" {
		if requireLive {
			t.Fatal("EAOP_REQUIRE_LIVE_PG16=1 is set but TASKFLOW_PG16_TEST_APP_URL is empty")
		}
		t.Skip("TASKFLOW_PG16_TEST_APP_URL not configured; skipping live PG16 integration test")
	}

	ctx := context.Background()
	pgStore, err := NewPGStore(ctx, dsn, 10, 2)
	if err != nil {
		t.Fatalf("NewPGStore: %v", err)
	}
	defer pgStore.Close()

	if err := pgStore.Ping(ctx); err != nil {
		t.Fatalf("PG16 Ping failed: %v", err)
	}

	// Verify current role is NOBYPASSRLS and NOSUPERUSER.
	var rolSuper, rolBypass bool
	if err := pgStore.Pool().QueryRow(ctx,
		"SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user",
	).Scan(&rolSuper, &rolBypass); err != nil {
		t.Fatalf("query role privileges: %v", err)
	}
	if rolSuper || rolBypass {
		t.Fatalf("app role MUST be NOSUPERUSER and NOBYPASSRLS, got rolsuper=%v rolbypassrls=%v", rolSuper, rolBypass)
	}

	tenantA := uuid.New()
	tenantB := uuid.New()
	userA := uuid.New()
	userHQ := uuid.New()

	scopeA := RLSScope{TenantID: tenantA, IsHQSupervisory: false}
	scopeB := RLSScope{TenantID: tenantB, IsHQSupervisory: false}
	scopeHQ := RLSScope{TenantID: tenantB, IsHQSupervisory: true}

	// 1. Tenant A creates a job and dispatches a run with Idempotency-Key.
	jobA, err := pgStore.CreateJob(ctx, scopeA, model.Job{
		Name:                "pg16-rls-job-" + uuid.NewString()[:8],
		ScheduleType:        model.ScheduleTypeOnce,
		ExecutorType:        model.ExecutorTypeNoop,
		MaxRetries:          2,
		RetryBackoffSeconds: 5,
		TimeoutSeconds:      30,
		MaxConcurrency:      3,
		Enabled:             true,
		CreatedBy:           userA,
	})
	if err != nil {
		t.Fatalf("Tenant A CreateJob: %v", err)
	}

	idemKey := "pg16-idem-" + uuid.NewString()[:8]
	res1, err := pgStore.CreateRunIdempotent(ctx, scopeA, model.Run{
		JobID:          jobA.ID,
		TriggerType:    model.TriggerTypeManual,
		IdempotencyKey: &idemKey,
		RequestHash:    "hash-v1",
		Payload:        json.RawMessage(`{"k":"v1"}`),
		MaxRetries:     2,
		CreatedBy:      userA,
	})
	if err != nil || res1.Replayed {
		t.Fatalf("CreateRunIdempotent #1 failed: replayed=%v err=%v", res1.Replayed, err)
	}

	// Replay with identical hash -> Replayed=true.
	res2, err := pgStore.CreateRunIdempotent(ctx, scopeA, model.Run{
		JobID:          jobA.ID,
		TriggerType:    model.TriggerTypeManual,
		IdempotencyKey: &idemKey,
		RequestHash:    "hash-v1",
		Payload:        json.RawMessage(`{"k":"v1"}`),
		MaxRetries:     2,
		CreatedBy:      userA,
	})
	if err != nil || !res2.Replayed || res2.Run.ID != res1.Run.ID {
		t.Fatalf("expected deterministic idempotent replay, got replayed=%v err=%v", res2.Replayed, err)
	}

	// Reuse key with different hash -> ErrIdempotencyConflict.
	if _, err := pgStore.CreateRunIdempotent(ctx, scopeA, model.Run{
		JobID:          jobA.ID,
		TriggerType:    model.TriggerTypeManual,
		IdempotencyKey: &idemKey,
		RequestHash:    "hash-v2-conflict",
		Payload:        json.RawMessage(`{"k":"v2"}`),
		MaxRetries:     2,
		CreatedBy:      userA,
	}); !errors.Is(err, ErrIdempotencyConflict) {
		t.Fatalf("expected ErrIdempotencyConflict, got: %v", err)
	}

	// 2. Tenant B MUST NOT see Tenant A's job or run (PG16 FORCE RLS).
	if _, err := pgStore.GetJob(ctx, scopeB, jobA.ID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("FORCE RLS violation: Tenant B saw Tenant A job (err=%v)", err)
	}
	if _, err := pgStore.GetRun(ctx, scopeB, res1.Run.ID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("FORCE RLS violation: Tenant B saw Tenant A run (err=%v)", err)
	}

	// 3. Unset tenant context MUST return 0 rows.
	var unsetCount int
	if err := pgStore.Pool().QueryRow(ctx, "SELECT COUNT(*) FROM tf_jobs").Scan(&unsetCount); err != nil {
		t.Fatalf("query with unset tenant context: %v", err)
	}
	if unsetCount != 0 {
		t.Fatalf("FORCE RLS violation: unset tenant context returned %d rows, want 0", unsetCount)
	}

	// 4. HQ Supervisory Scope CAN read Tenant A's job, but CANNOT write (app + PG16 RLS policy).
	hqJob, err := pgStore.GetJob(ctx, scopeHQ, jobA.ID)
	if err != nil || hqJob.ID != jobA.ID {
		t.Fatalf("HQ supervisory read failed: err=%v", err)
	}
	if _, err := pgStore.CreateJob(ctx, scopeHQ, model.Job{
		Name:         "hq-illegal-write",
		ScheduleType: model.ScheduleTypeOnce,
		ExecutorType: model.ExecutorTypeNoop,
		CreatedBy:    userHQ,
	}); !errors.Is(err, ErrHQReadOnly) {
		t.Fatalf("expected ErrHQReadOnly on HQ write, got: %v", err)
	}

	// Direct SQL write under app.hq_supervisory_scope='true' MUST also be rejected by PG16 RLS WITH CHECK!
	txHQ, err := pgStore.Pool().Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = txHQ.Rollback(ctx) }()
	_, _ = txHQ.Exec(ctx, "SELECT set_config('app.current_tenant_id', $1, true), set_config('app.hq_supervisory_scope', 'true', true)", tenantA.String())
	if _, err := txHQ.Exec(ctx, `
		INSERT INTO tf_jobs (id, tenant_id, name, schedule_type, executor_type, created_by)
		VALUES ($1, $2, 'hq-sql-bypass', 'ONCE', 'NOOP', $3)`,
		uuid.New(), tenantA, userHQ,
	); err == nil {
		t.Fatal("PG16 RLS violation: direct SQL INSERT succeeded under app.hq_supervisory_scope='true'")
	}

	// 5. Fencing token monotonic transition & stale zombie rejection + DLQ + Append-Only trigger check.
	if _, err := pgStore.MarkRunRunning(ctx, scopeA, res1.Run.ID, 5, "w1", 1, "trace-pg16"); err != nil {
		t.Fatalf("MarkRunRunning: %v", err)
	}
	if _, err := pgStore.CompleteRunSuccess(ctx, scopeA, res1.Run.ID, 4, json.RawMessage(`{}`), "trace-stale"); !errors.Is(err, ErrFencingTokenStale) {
		t.Fatalf("expected ErrFencingTokenStale for stale token 4 vs 5, got: %v", err)
	}
	_, dlq, err := pgStore.MoveRunToDLQ(ctx, scopeA, res1.Run.ID, 5, "simulated exhaustion", userA, "trace-dlq")
	if err != nil {
		t.Fatalf("MoveRunToDLQ: %v", err)
	}

	// 6. Verify Append-Only protection on tf_execution_logs & tf_dlq_audit_logs.
	txAudit, err := pgStore.Pool().Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = txAudit.Rollback(ctx) }()
	_, _ = txAudit.Exec(ctx, "SELECT set_config('app.current_tenant_id', $1, true), set_config('app.hq_supervisory_scope', 'false', true)", tenantA.String())

	if _, err := txAudit.Exec(ctx, "UPDATE tf_execution_logs SET message = 'tampered' WHERE run_id = $1", res1.Run.ID); err == nil {
		t.Fatal("Append-Only violation: UPDATE on tf_execution_logs succeeded")
	}
	_ = txAudit.Rollback(ctx)

	txAudit2, _ := pgStore.Pool().Begin(ctx)
	defer func() { _ = txAudit2.Rollback(ctx) }()
	_, _ = txAudit2.Exec(ctx, "SELECT set_config('app.current_tenant_id', $1, true), set_config('app.hq_supervisory_scope', 'false', true)", tenantA.String())
	if _, err := txAudit2.Exec(ctx, "DELETE FROM tf_dlq_audit_logs WHERE dlq_id = $1", dlq.ID); err == nil {
		t.Fatal("Append-Only violation: DELETE on tf_dlq_audit_logs succeeded")
	}
}
