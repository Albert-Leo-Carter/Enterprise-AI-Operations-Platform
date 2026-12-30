package store

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/model"
)

var (
	ErrNotFound            = errors.New("resource not found")
	ErrConflict            = errors.New("resource conflict")
	ErrIdempotencyConflict = errors.New("idempotency key reused with different payload")
	ErrFencingTokenStale   = errors.New("stale fencing token rejected to prevent split-brain overwrite")
	ErrDLQAlreadyRedriven  = errors.New("dead-letter entry has already been redriven")
	ErrHQReadOnly          = errors.New("HQ supervisory scope is strictly read-only")
)

// RLSScope defines the tenant & HQ supervisory context bound to every PG16 short transaction.
type RLSScope struct {
	TenantID        uuid.UUID
	IsHQSupervisory bool
}

// CreateRunResult reports whether a run was newly created or replayed via Idempotency-Key.
type CreateRunResult struct {
	Run      model.Run
	Replayed bool
}

// Store defines the persistence contract for TaskFlow.
// Every method opens a short transaction, binds PG16 FORCE RLS context, and commits immediately
// so no database connection is ever held across outbound HTTP/Webhook calls.
type Store interface {
	Ping(ctx context.Context) error
	Close()

	CreateJob(ctx context.Context, scope RLSScope, job model.Job) (model.Job, error)
	GetJob(ctx context.Context, scope RLSScope, jobID uuid.UUID) (model.Job, error)
	ListJobs(ctx context.Context, scope RLSScope, limit int) ([]model.Job, error)
	UpdateJobEnabled(ctx context.Context, scope RLSScope, jobID uuid.UUID, enabled bool) (model.Job, error)

	CreateRunIdempotent(ctx context.Context, scope RLSScope, run model.Run) (CreateRunResult, error)
	GetRun(ctx context.Context, scope RLSScope, runID uuid.UUID) (model.Run, error)
	ListRuns(ctx context.Context, scope RLSScope, jobID *uuid.UUID, status string, limit int) ([]model.Run, error)
	GetRunMaxFencingToken(ctx context.Context, scope RLSScope, runID uuid.UUID) (int64, error)

	// Short Tx A (before outbound I/O): atomically transition PENDING/RETRY_WAIT -> RUNNING with fencing token.
	MarkRunRunning(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, leaseOwner string, attempt int, traceID string) (model.Run, error)

	// Short Tx B (after outbound I/O): guarded by fencing_token == expected to prevent zombie overwrite.
	CompleteRunSuccess(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, resultSummary json.RawMessage, traceID string) (model.Run, error)
	ScheduleRunRetry(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, nextRetryAt time.Time, errMsg string, traceID string) (model.Run, error)
	MoveRunToDLQ(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, errMsg string, actorUserID uuid.UUID, traceID string) (model.Run, model.DeadLetter, error)
	CancelRun(ctx context.Context, scope RLSScope, runID uuid.UUID, traceID string) (model.Run, error)

	ListExecutionLogs(ctx context.Context, scope RLSScope, runID uuid.UUID, limit int) ([]model.ExecutionLog, error)
	ListDeadLetters(ctx context.Context, scope RLSScope, status string, limit int) ([]model.DeadLetter, error)
	RedriveDeadLetter(ctx context.Context, scope RLSScope, dlqID uuid.UUID, actorUserID uuid.UUID, reason string, traceID string) (model.DeadLetter, model.Run, error)
}
