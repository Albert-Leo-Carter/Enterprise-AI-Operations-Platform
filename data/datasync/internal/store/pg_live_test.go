package store

import (
	"context"
	"os"
	"testing"
	"time"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
)

func TestLivePG16NoBypassRLSForceRLSHQReadOnlyAndAppendOnly(t *testing.T) {
	requireLive := os.Getenv("EAOP_REQUIRE_LIVE_PG16") == "1"
	dsn := os.Getenv("DATASYNC_PG16_TEST_APP_URL")
	if dsn == "" {
		if requireLive {
			t.Fatal("EAOP_REQUIRE_LIVE_PG16=1 is set, but DATASYNC_PG16_TEST_APP_URL is empty")
		}
		t.Skip("skipping live PG16 test (DATASYNC_PG16_TEST_APP_URL not set)")
	}

	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()

	st, err := NewPGStore(ctx, dsn, 10, 1, 5*time.Minute, 30*time.Second)
	if err != nil {
		t.Fatalf("connect live PG16: %v", err)
	}
	defer st.Close()

	if err := st.Ping(ctx); err != nil {
		t.Fatalf("PG16 ping failed: %v", err)
	}

	// 1. Verify runtime role is strictly non-superuser and NOBYPASSRLS.
	var roleName string
	var rolSuper, rolBypassRLS bool
	err = st.Pool().QueryRow(ctx, `
		SELECT rolname, rolsuper, rolbypassrls
		FROM pg_roles
		WHERE rolname = current_user
	`).Scan(&roleName, &rolSuper, &rolBypassRLS)
	if err != nil {
		t.Fatalf("query current role: %v", err)
	}
	if rolSuper || rolBypassRLS {
		t.Fatalf("runtime role %q MUST be NOSUPERUSER NOBYPASSRLS, got super=%v bypassrls=%v", roleName, rolSuper, rolBypassRLS)
	}

	// 2. Verify ALL 5 tables have ENABLE + FORCE ROW LEVEL SECURITY.
	expectedTables := []string{
		"datasync_connectors",
		"datasync_pipelines",
		"datasync_sync_runs",
		"datasync_sync_batch_logs",
		"datasync_audit_events",
	}
	for _, tbl := range expectedTables {
		var rlsEnabled, rlsForced bool
		err := st.Pool().QueryRow(ctx, `
			SELECT relrowsecurity, relforcerowsecurity
			FROM pg_class
			WHERE relname = $1 AND relkind = 'r'
		`, tbl).Scan(&rlsEnabled, &rlsForced)
		if err != nil {
			t.Fatalf("inspect RLS on %s: %v", tbl, err)
		}
		if !rlsEnabled || !rlsForced {
			t.Fatalf("table %s MUST have ENABLE + FORCE RLS, got enabled=%v forced=%v", tbl, rlsEnabled, rlsForced)
		}
	}

	// 3. Tenant isolation: Tenant A creates connector, pipeline, run, batch log, and audit event.
	tenantA := uuid.New()
	tenantB := uuid.New()
	userA := uuid.New()
	scopeA := TenantScope{TenantID: tenantA}
	scopeB := TenantScope{TenantID: tenantB}
	scopeHQ := TenantScope{TenantID: tenantA, IsHQSupervisory: true}

	connA, err := st.CreateConnector(ctx, scopeA, model.Connector{
		Name:      "pg16-rls-conn-a-" + uuid.NewString()[:8],
		Protocol:  model.ProtocolMock,
		Endpoint:  "mock://tenant-a",
		Enabled:   true,
		CreatedBy: userA,
	})
	if err != nil {
		t.Fatalf("create connector A: %v", err)
	}

	pipeA, err := st.CreatePipeline(ctx, scopeA, model.Pipeline{
		Name:              "pg16-rls-pipe-a-" + uuid.NewString()[:8],
		SourceConnectorID: connA.ID,
		MaxConcurrency:    4,
		ChannelBufferSize: 8,
		BatchSize:         10,
		MaxPayloadBytes:   1048576,
		TimeoutSeconds:    30,
		CheckpointField:   "cursor",
		Enabled:           true,
		CreatedBy:         userA,
	})
	if err != nil {
		t.Fatalf("create pipeline A: %v", err)
	}

	runA, replayed, err := st.BeginOrGetSyncRun(ctx, scopeA, model.SyncRun{
		PipelineID:     pipeA.ID,
		IdempotencyKey: "pg16-idem-" + uuid.NewString(),
		PayloadHash:    "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		TriggeredBy:    userA,
		TraceID:        "trace-pg16-live",
	})
	if err != nil || replayed {
		t.Fatalf("begin sync run A: err=%v replayed=%v", err, replayed)
	}

	batchID := uuid.New()
	if err := st.InsertSyncBatchLog(ctx, scopeA, model.SyncBatchLog{
		ID:               batchID,
		RunID:            runA.ID,
		PipelineID:       pipeA.ID,
		BatchSeq:         1,
		RecordsInBatch:   10,
		BytesInBatch:     512,
		CheckpointCursor: "cur-000010",
		DecimalSum:       "100000000000000000.000010",
		Status:           "COMMITTED",
		TraceID:          "trace-pg16-live",
	}); err != nil {
		t.Fatalf("insert batch log A: %v", err)
	}

	auditID := uuid.New()
	if err := st.InsertAuditEvent(ctx, scopeA, model.AuditEvent{
		ID:           auditID,
		EventType:    "SYNC_RUN_SUCCEEDED",
		ResourceType: "sync_run",
		ResourceID:   runA.ID.String(),
		ActorUserID:  userA,
		TraceID:      "trace-pg16-live",
		Metadata:     map[string]any{"ok": true},
	}); err != nil {
		t.Fatalf("insert audit event A: %v", err)
	}

	// Tenant B MUST see 0 rows of Tenant A!
	connsB, err := st.ListConnectors(ctx, scopeB)
	if err != nil {
		t.Fatalf("list connectors as B: %v", err)
	}
	for _, c := range connsB {
		if c.ID == connA.ID {
			t.Fatalf("RLS BREACH: Tenant B observed Tenant A connector %s", connA.ID)
		}
	}

	// Empty tenant context MUST see 0 rows!
	connsEmpty, err := st.ListConnectors(ctx, TenantScope{})
	if err != nil {
		t.Fatalf("list connectors with empty scope: %v", err)
	}
	if len(connsEmpty) != 0 {
		t.Fatalf("RLS BREACH: empty tenant scope saw %d connectors", len(connsEmpty))
	}

	// 4. HQ Supervisory Scope: CAN read Tenant A's connector, CANNOT write (PG16 RLS blocks INSERT).
	connsHQ, err := st.ListConnectors(ctx, scopeHQ)
	if err != nil {
		t.Fatalf("HQ list connectors: %v", err)
	}
	foundByHQ := false
	for _, c := range connsHQ {
		if c.ID == connA.ID {
			foundByHQ = true
			break
		}
	}
	if !foundByHQ {
		t.Fatalf("expected HQ supervisory scope to read Tenant A connector")
	}

	if _, err := st.CreateConnector(ctx, scopeHQ, model.Connector{
		Name:      "hq-forbidden-insert",
		Protocol:  model.ProtocolMock,
		Endpoint:  "mock://hq-blocked",
		Enabled:   true,
		CreatedBy: userA,
	}); err == nil {
		t.Fatalf("RLS BREACH: HQ supervisory scope INSERT should have been blocked by PG16 RLS")
	}

	// 5. Append-Only trigger verification: UPDATE and DELETE on datasync_sync_batch_logs & datasync_audit_events MUST fail!
	for _, stmt := range []string{
		`UPDATE datasync_sync_batch_logs SET records_in_batch = 999 WHERE id = $1`,
		`DELETE FROM datasync_sync_batch_logs WHERE id = $1`,
	} {
		tx, txErr := st.Pool().Begin(ctx)
		if txErr != nil {
			t.Fatalf("begin tx: %v", txErr)
		}
		_, _ = tx.Exec(ctx, "SELECT set_config('app.current_tenant_id', $1, true)", tenantA.String())
		_, mutErr := tx.Exec(ctx, stmt, batchID)
		_ = tx.Rollback(ctx)
		if mutErr == nil {
			t.Fatalf("APPEND-ONLY BREACH: statement %q succeeded on datasync_sync_batch_logs", stmt)
		}
	}

	for _, stmt := range []string{
		`UPDATE datasync_audit_events SET event_type = 'TAMPERED' WHERE id = $1`,
		`DELETE FROM datasync_audit_events WHERE id = $1`,
	} {
		tx, txErr := st.Pool().Begin(ctx)
		if txErr != nil {
			t.Fatalf("begin tx: %v", txErr)
		}
		_, _ = tx.Exec(ctx, "SELECT set_config('app.current_tenant_id', $1, true)", tenantA.String())
		_, mutErr := tx.Exec(ctx, stmt, auditID)
		_ = tx.Rollback(ctx)
		if mutErr == nil {
			t.Fatalf("APPEND-ONLY BREACH: statement %q succeeded on datasync_audit_events", stmt)
		}
	}
}
