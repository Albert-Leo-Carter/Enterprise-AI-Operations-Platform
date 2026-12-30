package store

import (
	"context"
	"encoding/json"
	"fmt"
	"sort"
	"sync"
	"time"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/model"
)

// MemoryStore is a thread-safe in-memory implementation of Store for unit tests.
// It mirrors PG16 FORCE RLS tenant isolation, HQ read-only semantics, idempotency checks,
// and fencing-token guards.
type MemoryStore struct {
	mu           sync.RWMutex
	jobs         map[uuid.UUID]model.Job
	runs         map[uuid.UUID]model.Run
	idempotency  map[string]uuid.UUID // key: tenantID + ":" + idempotencyKey
	deadLetters  map[uuid.UUID]model.DeadLetter
	execLogs     []model.ExecutionLog
	dlqAuditLogs []model.DLQAuditLog
}

// NewMemoryStore initializes an empty MemoryStore.
func NewMemoryStore() *MemoryStore {
	return &MemoryStore{
		jobs:        make(map[uuid.UUID]model.Job),
		runs:        make(map[uuid.UUID]model.Run),
		idempotency: make(map[string]uuid.UUID),
		deadLetters: make(map[uuid.UUID]model.DeadLetter),
	}
}

func (m *MemoryStore) Ping(ctx context.Context) error { return nil }
func (m *MemoryStore) Close()                         {}

func visibleToScope(scope RLSScope, resourceTenant uuid.UUID) bool {
	return scope.IsHQSupervisory || scope.TenantID == resourceTenant
}

func (m *MemoryStore) CreateJob(ctx context.Context, scope RLSScope, job model.Job) (model.Job, error) {
	if scope.IsHQSupervisory {
		return model.Job{}, ErrHQReadOnly
	}
	m.mu.Lock()
	defer m.mu.Unlock()

	for _, existing := range m.jobs {
		if existing.TenantID == scope.TenantID && existing.Name == job.Name {
			return model.Job{}, fmt.Errorf("%w: job name %q already exists in tenant", ErrConflict, job.Name)
		}
	}
	if job.ID == uuid.Nil {
		job.ID = uuid.New()
	}
	now := time.Now().UTC()
	job.TenantID = scope.TenantID
	if job.HTTPMethod == "" {
		job.HTTPMethod = "POST"
	}
	job.CreatedAt = now
	job.UpdatedAt = now
	m.jobs[job.ID] = job
	return job, nil
}

func (m *MemoryStore) GetJob(ctx context.Context, scope RLSScope, jobID uuid.UUID) (model.Job, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	j, ok := m.jobs[jobID]
	if !ok || !visibleToScope(scope, j.TenantID) {
		return model.Job{}, ErrNotFound
	}
	return j, nil
}

func (m *MemoryStore) ListJobs(ctx context.Context, scope RLSScope, limit int) ([]model.Job, error) {
	if limit <= 0 {
		limit = 50
	}
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]model.Job, 0)
	for _, j := range m.jobs {
		if visibleToScope(scope, j.TenantID) {
			out = append(out, j)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
	if len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemoryStore) UpdateJobEnabled(ctx context.Context, scope RLSScope, jobID uuid.UUID, enabled bool) (model.Job, error) {
	if scope.IsHQSupervisory {
		return model.Job{}, ErrHQReadOnly
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	j, ok := m.jobs[jobID]
	if !ok || j.TenantID != scope.TenantID {
		return model.Job{}, ErrNotFound
	}
	j.Enabled = enabled
	j.UpdatedAt = time.Now().UTC()
	m.jobs[jobID] = j
	return j, nil
}

func (m *MemoryStore) CreateRunIdempotent(ctx context.Context, scope RLSScope, run model.Run) (CreateRunResult, error) {
	if scope.IsHQSupervisory {
		return CreateRunResult{}, ErrHQReadOnly
	}
	m.mu.Lock()
	defer m.mu.Unlock()

	if run.IdempotencyKey != nil && *run.IdempotencyKey != "" {
		ikey := scope.TenantID.String() + ":" + *run.IdempotencyKey
		if existingID, ok := m.idempotency[ikey]; ok {
			existing := m.runs[existingID]
			if existing.RequestHash != run.RequestHash {
				return CreateRunResult{}, ErrIdempotencyConflict
			}
			return CreateRunResult{Run: existing, Replayed: true}, nil
		}
	}

	if run.ID == uuid.Nil {
		run.ID = uuid.New()
	}
	now := time.Now().UTC()
	run.TenantID = scope.TenantID
	if run.Status == "" {
		run.Status = model.RunStatusPending
	}
	if run.ScheduledFor.IsZero() {
		run.ScheduledFor = now
	}
	run.CreatedAt = now
	run.UpdatedAt = now
	m.runs[run.ID] = run
	if run.IdempotencyKey != nil && *run.IdempotencyKey != "" {
		m.idempotency[scope.TenantID.String()+":"+*run.IdempotencyKey] = run.ID
	}
	m.execLogs = append(m.execLogs, model.ExecutionLog{
		ID:        uuid.New(),
		TenantID:  run.TenantID,
		JobID:     run.JobID,
		RunID:     run.ID,
		Attempt:   run.Attempt,
		EventType: "DISPATCHED",
		Message:   "Run enqueued for distributed execution",
		Metadata:  json.RawMessage(`{}`),
		TraceID:   run.TraceID,
		CreatedAt: now,
	})
	return CreateRunResult{Run: run, Replayed: false}, nil
}

func (m *MemoryStore) GetRun(ctx context.Context, scope RLSScope, runID uuid.UUID) (model.Run, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	r, ok := m.runs[runID]
	if !ok || !visibleToScope(scope, r.TenantID) {
		return model.Run{}, ErrNotFound
	}
	return r, nil
}

func (m *MemoryStore) ListRuns(ctx context.Context, scope RLSScope, jobID *uuid.UUID, status string, limit int) ([]model.Run, error) {
	if limit <= 0 {
		limit = 50
	}
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]model.Run, 0)
	for _, r := range m.runs {
		if !visibleToScope(scope, r.TenantID) {
			continue
		}
		if jobID != nil && r.JobID != *jobID {
			continue
		}
		if status != "" && r.Status != status {
			continue
		}
		out = append(out, r)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
	if len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemoryStore) GetRunMaxFencingToken(ctx context.Context, scope RLSScope, runID uuid.UUID) (int64, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	r, ok := m.runs[runID]
	if !ok || !visibleToScope(scope, r.TenantID) {
		return 0, ErrNotFound
	}
	return r.FencingToken, nil
}

func (m *MemoryStore) MarkRunRunning(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, leaseOwner string, attempt int, traceID string) (model.Run, error) {
	if scope.IsHQSupervisory {
		return model.Run{}, ErrHQReadOnly
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.runs[runID]
	if !ok || r.TenantID != scope.TenantID {
		return model.Run{}, ErrNotFound
	}
	if r.FencingToken >= fencingToken || (r.Status != model.RunStatusPending && r.Status != model.RunStatusRetryWait) {
		return model.Run{}, ErrFencingTokenStale
	}
	now := time.Now().UTC()
	r.Status = model.RunStatusRunning
	r.FencingToken = fencingToken
	r.LeaseOwner = leaseOwner
	r.Attempt = attempt
	if r.StartedAt == nil {
		r.StartedAt = &now
	}
	r.UpdatedAt = now
	m.runs[runID] = r
	m.execLogs = append(m.execLogs, model.ExecutionLog{
		ID:           uuid.New(),
		TenantID:     r.TenantID,
		JobID:        r.JobID,
		RunID:        r.ID,
		Attempt:      attempt,
		FencingToken: fencingToken,
		EventType:    "STARTED",
		Message:      fmt.Sprintf("Worker %s acquired lease and started attempt %d", leaseOwner, attempt),
		Metadata:     json.RawMessage(`{}`),
		TraceID:      traceID,
		CreatedAt:    now,
	})
	return r, nil
}

func (m *MemoryStore) CompleteRunSuccess(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, resultSummary json.RawMessage, traceID string) (model.Run, error) {
	if scope.IsHQSupervisory {
		return model.Run{}, ErrHQReadOnly
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.runs[runID]
	if !ok || r.TenantID != scope.TenantID {
		return model.Run{}, ErrNotFound
	}
	if r.FencingToken != fencingToken || r.Status != model.RunStatusRunning {
		return model.Run{}, ErrFencingTokenStale
	}
	now := time.Now().UTC()
	r.Status = model.RunStatusSucceeded
	r.FinishedAt = &now
	r.LastError = ""
	r.ResultSummary = resultSummary
	r.UpdatedAt = now
	m.runs[runID] = r
	m.execLogs = append(m.execLogs, model.ExecutionLog{
		ID:           uuid.New(),
		TenantID:     r.TenantID,
		JobID:        r.JobID,
		RunID:        r.ID,
		Attempt:      r.Attempt,
		FencingToken: fencingToken,
		EventType:    "SUCCEEDED",
		Message:      "Run completed successfully",
		Metadata:     resultSummary,
		TraceID:      traceID,
		CreatedAt:    now,
	})
	return r, nil
}

func (m *MemoryStore) ScheduleRunRetry(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, nextRetryAt time.Time, errMsg string, traceID string) (model.Run, error) {
	if scope.IsHQSupervisory {
		return model.Run{}, ErrHQReadOnly
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.runs[runID]
	if !ok || r.TenantID != scope.TenantID {
		return model.Run{}, ErrNotFound
	}
	if r.FencingToken != fencingToken || r.Status != model.RunStatusRunning {
		return model.Run{}, ErrFencingTokenStale
	}
	now := time.Now().UTC()
	nr := nextRetryAt.UTC()
	r.Status = model.RunStatusRetryWait
	r.NextRetryAt = &nr
	r.LastError = errMsg
	r.UpdatedAt = now
	m.runs[runID] = r
	m.execLogs = append(m.execLogs, model.ExecutionLog{
		ID:           uuid.New(),
		TenantID:     r.TenantID,
		JobID:        r.JobID,
		RunID:        r.ID,
		Attempt:      r.Attempt,
		FencingToken: fencingToken,
		EventType:    "RETRY_SCHEDULED",
		Message:      errMsg,
		Metadata:     json.RawMessage(`{}`),
		TraceID:      traceID,
		CreatedAt:    now,
	})
	return r, nil
}

func (m *MemoryStore) MoveRunToDLQ(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, errMsg string, actorUserID uuid.UUID, traceID string) (model.Run, model.DeadLetter, error) {
	if scope.IsHQSupervisory {
		return model.Run{}, model.DeadLetter{}, ErrHQReadOnly
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.runs[runID]
	if !ok || r.TenantID != scope.TenantID {
		return model.Run{}, model.DeadLetter{}, ErrNotFound
	}
	if r.FencingToken != fencingToken || r.Status != model.RunStatusRunning {
		return model.Run{}, model.DeadLetter{}, ErrFencingTokenStale
	}
	now := time.Now().UTC()
	r.Status = model.RunStatusDeadLettered
	r.FinishedAt = &now
	r.LastError = errMsg
	r.UpdatedAt = now
	m.runs[runID] = r

	dlq := model.DeadLetter{
		ID:           uuid.New(),
		TenantID:     r.TenantID,
		JobID:        r.JobID,
		RunID:        r.ID,
		Payload:      r.Payload,
		ErrorMessage: errMsg,
		Attempts:     r.Attempt,
		Status:       model.DLQStatusPendingRedrive,
		CreatedAt:    now,
		UpdatedAt:    now,
	}
	m.deadLetters[dlq.ID] = dlq
	m.execLogs = append(m.execLogs, model.ExecutionLog{
		ID:           uuid.New(),
		TenantID:     r.TenantID,
		JobID:        r.JobID,
		RunID:        r.ID,
		Attempt:      r.Attempt,
		FencingToken: fencingToken,
		EventType:    "DEAD_LETTERED",
		Message:      errMsg,
		Metadata:     json.RawMessage(`{}`),
		TraceID:      traceID,
		CreatedAt:    now,
	})
	m.dlqAuditLogs = append(m.dlqAuditLogs, model.DLQAuditLog{
		ID:          uuid.New(),
		TenantID:    dlq.TenantID,
		DLQID:       dlq.ID,
		RunID:       dlq.RunID,
		Action:      "ENQUEUED",
		ActorUserID: actorUserID,
		Reason:      "Retries exhausted; moved to dead letter queue",
		TraceID:     traceID,
		CreatedAt:   now,
	})
	return r, dlq, nil
}

func (m *MemoryStore) CancelRun(ctx context.Context, scope RLSScope, runID uuid.UUID, traceID string) (model.Run, error) {
	if scope.IsHQSupervisory {
		return model.Run{}, ErrHQReadOnly
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.runs[runID]
	if !ok || r.TenantID != scope.TenantID {
		return model.Run{}, ErrNotFound
	}
	if r.Status != model.RunStatusPending && r.Status != model.RunStatusRetryWait && r.Status != model.RunStatusRunning {
		return model.Run{}, ErrConflict
	}
	now := time.Now().UTC()
	r.Status = model.RunStatusCancelled
	r.FinishedAt = &now
	r.UpdatedAt = now
	m.runs[runID] = r
	return r, nil
}

func (m *MemoryStore) ListExecutionLogs(ctx context.Context, scope RLSScope, runID uuid.UUID, limit int) ([]model.ExecutionLog, error) {
	if limit <= 0 {
		limit = 50
	}
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]model.ExecutionLog, 0)
	for _, l := range m.execLogs {
		if l.RunID == runID && visibleToScope(scope, l.TenantID) {
			out = append(out, l)
		}
	}
	if len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemoryStore) ListDeadLetters(ctx context.Context, scope RLSScope, status string, limit int) ([]model.DeadLetter, error) {
	if limit <= 0 {
		limit = 50
	}
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]model.DeadLetter, 0)
	for _, d := range m.deadLetters {
		if !visibleToScope(scope, d.TenantID) {
			continue
		}
		if status != "" && d.Status != status {
			continue
		}
		out = append(out, d)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
	if len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemoryStore) RedriveDeadLetter(ctx context.Context, scope RLSScope, dlqID uuid.UUID, actorUserID uuid.UUID, reason string, traceID string) (model.DeadLetter, model.Run, error) {
	if scope.IsHQSupervisory {
		return model.DeadLetter{}, model.Run{}, ErrHQReadOnly
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	dlq, ok := m.deadLetters[dlqID]
	if !ok || dlq.TenantID != scope.TenantID {
		return model.DeadLetter{}, model.Run{}, ErrNotFound
	}
	if dlq.Status != model.DLQStatusPendingRedrive {
		return model.DeadLetter{}, model.Run{}, ErrDLQAlreadyRedriven
	}
	job, ok := m.jobs[dlq.JobID]
	if !ok {
		return model.DeadLetter{}, model.Run{}, ErrNotFound
	}
	now := time.Now().UTC()
	newRunID := uuid.New()
	newRun := model.Run{
		ID:                newRunID,
		TenantID:          dlq.TenantID,
		JobID:             dlq.JobID,
		TriggerType:       model.TriggerTypeDLQRedrive,
		Status:            model.RunStatusPending,
		Payload:           dlq.Payload,
		Attempt:           0,
		MaxRetries:        job.MaxRetries,
		FencingToken:      0,
		ScheduledFor:      now,
		RedrivenFromDLQID: &dlq.ID,
		TraceID:           traceID,
		CreatedBy:         actorUserID,
		CreatedAt:         now,
		UpdatedAt:         now,
	}
	m.runs[newRun.ID] = newRun

	dlq.Status = model.DLQStatusRedriven
	dlq.RedrivenRunID = &newRunID
	dlq.RedrivenBy = &actorUserID
	dlq.RedrivenAt = &now
	dlq.UpdatedAt = now
	m.deadLetters[dlq.ID] = dlq

	m.dlqAuditLogs = append(m.dlqAuditLogs, model.DLQAuditLog{
		ID:          uuid.New(),
		TenantID:    dlq.TenantID,
		DLQID:       dlq.ID,
		RunID:       dlq.RunID,
		Action:      "REDRIVEN",
		ActorUserID: actorUserID,
		TargetRunID: &newRunID,
		Reason:      reason,
		TraceID:     traceID,
		CreatedAt:   now,
	})
	return dlq, newRun, nil
}
