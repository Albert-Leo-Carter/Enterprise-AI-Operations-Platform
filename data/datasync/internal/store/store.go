package store

import (
	"context"
	"errors"
	"time"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
)

var (
	ErrNotFound            = errors.New("resource not found")
	ErrConflict            = errors.New("resource already exists")
	ErrIdempotencyConflict = errors.New("idempotency key reused with different payload")
)

// TenantScope carries the verified RLS context for every short DB transaction.
type TenantScope struct {
	TenantID        uuid.UUID
	IsHQSupervisory bool
}

// Store defines persistence operations for eaop-datasync-api.
// Every method executes within a short transaction and releases the DB connection before returning.
type Store interface {
	Ping(ctx context.Context) error
	Close()

	CreateConnector(ctx context.Context, scope TenantScope, c model.Connector) (model.Connector, error)
	ListConnectors(ctx context.Context, scope TenantScope) ([]model.Connector, error)
	GetConnector(ctx context.Context, scope TenantScope, id uuid.UUID) (model.Connector, error)
	DeleteConnector(ctx context.Context, scope TenantScope, id uuid.UUID) error

	CreatePipeline(ctx context.Context, scope TenantScope, p model.Pipeline) (model.Pipeline, error)
	ListPipelines(ctx context.Context, scope TenantScope) ([]model.Pipeline, error)
	GetPipeline(ctx context.Context, scope TenantScope, id uuid.UUID) (model.Pipeline, error)

	// BeginOrGetSyncRun atomically creates a RUNNING sync run or returns an existing idempotent run.
	// Returns (run, replayed, err). Reusing an idempotency_key with a different payload_hash returns ErrIdempotencyConflict.
	BeginOrGetSyncRun(ctx context.Context, scope TenantScope, run model.SyncRun) (model.SyncRun, bool, error)
	CompleteSyncRun(ctx context.Context, scope TenantScope, run model.SyncRun, advanceCheckpoint bool) (model.SyncRun, error)
	ListSyncRuns(ctx context.Context, scope TenantScope, pipelineID *uuid.UUID) ([]model.SyncRun, error)
	GetSyncRun(ctx context.Context, scope TenantScope, id uuid.UUID) (model.SyncRun, error)

	InsertSyncBatchLog(ctx context.Context, scope TenantScope, log model.SyncBatchLog) error
	ListSyncBatchLogs(ctx context.Context, scope TenantScope, runID uuid.UUID) ([]model.SyncBatchLog, error)

	InsertAuditEvent(ctx context.Context, scope TenantScope, ev model.AuditEvent) error
	ListAuditEvents(ctx context.Context, scope TenantScope, limit int) ([]model.AuditEvent, error)
}

// NowUTC returns current UTC timestamp truncated to microseconds (matching PG TIMESTAMPTZ).
func NowUTC() time.Time {
	return time.Now().UTC().Truncate(time.Microsecond)
}
