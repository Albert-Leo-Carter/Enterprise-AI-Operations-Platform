package store

import (
	"context"
	"errors"
	"sort"
	"sync"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
)

// MemoryStore is a thread-safe in-memory Store enforcing tenant isolation and HQ read-only rules for unit tests.
type MemoryStore struct {
	mu         sync.RWMutex
	pingErr    error
	connectors map[uuid.UUID]model.Connector
	pipelines  map[uuid.UUID]model.Pipeline
	runs       map[uuid.UUID]model.SyncRun
	batchLogs  []model.SyncBatchLog
	auditLogs  []model.AuditEvent
}

func NewMemoryStore() *MemoryStore {
	return &MemoryStore{
		connectors: make(map[uuid.UUID]model.Connector),
		pipelines:  make(map[uuid.UUID]model.Pipeline),
		runs:       make(map[uuid.UUID]model.SyncRun),
	}
}

func (m *MemoryStore) SetPingError(err error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.pingErr = err
}

func (m *MemoryStore) Ping(_ context.Context) error {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return m.pingErr
}

func (m *MemoryStore) Close() {}

func canRead(scope TenantScope, rowTenant uuid.UUID) bool {
	return scope.IsHQSupervisory || (scope.TenantID != uuid.Nil && rowTenant == scope.TenantID)
}

func requireWriteScope(scope TenantScope) error {
	if scope.IsHQSupervisory || scope.TenantID == uuid.Nil {
		return errors.New("write blocked by tenant/HQ RLS policy")
	}
	return nil
}

func (m *MemoryStore) CreateConnector(_ context.Context, scope TenantScope, c model.Connector) (model.Connector, error) {
	if err := requireWriteScope(scope); err != nil {
		return model.Connector{}, err
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, existing := range m.connectors {
		if existing.TenantID == scope.TenantID && existing.Name == c.Name {
			return model.Connector{}, ErrConflict
		}
	}
	now := NowUTC()
	if c.ID == uuid.Nil {
		c.ID = uuid.New()
	}
	c.TenantID = scope.TenantID
	c.HasCredentials = c.EncryptedCredentials != ""
	c.CreatedAt = now
	c.UpdatedAt = now
	m.connectors[c.ID] = c
	return c, nil
}

func (m *MemoryStore) ListConnectors(_ context.Context, scope TenantScope) ([]model.Connector, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]model.Connector, 0)
	for _, c := range m.connectors {
		if canRead(scope, c.TenantID) {
			out = append(out, c)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
	return out, nil
}

func (m *MemoryStore) GetConnector(_ context.Context, scope TenantScope, id uuid.UUID) (model.Connector, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	c, ok := m.connectors[id]
	if !ok || !canRead(scope, c.TenantID) {
		return model.Connector{}, ErrNotFound
	}
	return c, nil
}

func (m *MemoryStore) DeleteConnector(_ context.Context, scope TenantScope, id uuid.UUID) error {
	if err := requireWriteScope(scope); err != nil {
		return err
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.connectors[id]
	if !ok || c.TenantID != scope.TenantID {
		return ErrNotFound
	}
	delete(m.connectors, id)
	return nil
}

func (m *MemoryStore) CreatePipeline(_ context.Context, scope TenantScope, p model.Pipeline) (model.Pipeline, error) {
	if err := requireWriteScope(scope); err != nil {
		return model.Pipeline{}, err
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, existing := range m.pipelines {
		if existing.TenantID == scope.TenantID && existing.Name == p.Name {
			return model.Pipeline{}, ErrConflict
		}
	}
	now := NowUTC()
	if p.ID == uuid.Nil {
		p.ID = uuid.New()
	}
	p.TenantID = scope.TenantID
	p.CreatedAt = now
	p.UpdatedAt = now
	m.pipelines[p.ID] = p
	return p, nil
}

func (m *MemoryStore) ListPipelines(_ context.Context, scope TenantScope) ([]model.Pipeline, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]model.Pipeline, 0)
	for _, p := range m.pipelines {
		if canRead(scope, p.TenantID) {
			out = append(out, p)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
	return out, nil
}

func (m *MemoryStore) GetPipeline(_ context.Context, scope TenantScope, id uuid.UUID) (model.Pipeline, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	p, ok := m.pipelines[id]
	if !ok || !canRead(scope, p.TenantID) {
		return model.Pipeline{}, ErrNotFound
	}
	return p, nil
}

func (m *MemoryStore) BeginOrGetSyncRun(_ context.Context, scope TenantScope, run model.SyncRun) (model.SyncRun, bool, error) {
	if err := requireWriteScope(scope); err != nil {
		return model.SyncRun{}, false, err
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, existing := range m.runs {
		if existing.TenantID == scope.TenantID && existing.IdempotencyKey == run.IdempotencyKey {
			if existing.PayloadHash != run.PayloadHash {
				return model.SyncRun{}, false, ErrIdempotencyConflict
			}
			return existing, true, nil
		}
	}
	if run.ID == uuid.Nil {
		run.ID = uuid.New()
	}
	run.TenantID = scope.TenantID
	run.Status = model.RunStatusRunning
	run.StartedAt = NowUTC()
	if run.DecimalChecksum == "" {
		run.DecimalChecksum = "0"
	}
	m.runs[run.ID] = run
	return run, false, nil
}

func (m *MemoryStore) CompleteSyncRun(_ context.Context, scope TenantScope, run model.SyncRun, advanceCheckpoint bool) (model.SyncRun, error) {
	if err := requireWriteScope(scope); err != nil {
		return model.SyncRun{}, err
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	now := NowUTC()
	run.FinishedAt = &now
	m.runs[run.ID] = run
	if advanceCheckpoint && run.EndCursor != "" {
		if p, ok := m.pipelines[run.PipelineID]; ok && p.TenantID == scope.TenantID {
			p.CheckpointCursor = run.EndCursor
			p.UpdatedAt = now
			m.pipelines[p.ID] = p
		}
	}
	return run, nil
}

func (m *MemoryStore) ListSyncRuns(_ context.Context, scope TenantScope, pipelineID *uuid.UUID) ([]model.SyncRun, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]model.SyncRun, 0)
	for _, r := range m.runs {
		if !canRead(scope, r.TenantID) {
			continue
		}
		if pipelineID != nil && r.PipelineID != *pipelineID {
			continue
		}
		out = append(out, r)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].StartedAt.After(out[j].StartedAt) })
	return out, nil
}

func (m *MemoryStore) GetSyncRun(_ context.Context, scope TenantScope, id uuid.UUID) (model.SyncRun, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	r, ok := m.runs[id]
	if !ok || !canRead(scope, r.TenantID) {
		return model.SyncRun{}, ErrNotFound
	}
	return r, nil
}

func (m *MemoryStore) InsertSyncBatchLog(_ context.Context, scope TenantScope, log model.SyncBatchLog) error {
	if err := requireWriteScope(scope); err != nil {
		return err
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	if log.ID == uuid.Nil {
		log.ID = uuid.New()
	}
	log.TenantID = scope.TenantID
	log.CreatedAt = NowUTC()
	m.batchLogs = append(m.batchLogs, log)
	return nil
}

func (m *MemoryStore) ListSyncBatchLogs(_ context.Context, scope TenantScope, runID uuid.UUID) ([]model.SyncBatchLog, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]model.SyncBatchLog, 0)
	for _, b := range m.batchLogs {
		if b.RunID == runID && canRead(scope, b.TenantID) {
			out = append(out, b)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].BatchSeq < out[j].BatchSeq })
	return out, nil
}

func (m *MemoryStore) InsertAuditEvent(_ context.Context, scope TenantScope, ev model.AuditEvent) error {
	if err := requireWriteScope(scope); err != nil {
		return err
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	if ev.ID == uuid.Nil {
		ev.ID = uuid.New()
	}
	ev.TenantID = scope.TenantID
	ev.CreatedAt = NowUTC()
	m.auditLogs = append(m.auditLogs, ev)
	return nil
}

func (m *MemoryStore) ListAuditEvents(_ context.Context, scope TenantScope, limit int) ([]model.AuditEvent, error) {
	if limit <= 0 || limit > 500 {
		limit = 100
	}
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]model.AuditEvent, 0)
	for i := len(m.auditLogs) - 1; i >= 0 && len(out) < limit; i-- {
		if canRead(scope, m.auditLogs[i].TenantID) {
			out = append(out, m.auditLogs[i])
		}
	}
	return out, nil
}
