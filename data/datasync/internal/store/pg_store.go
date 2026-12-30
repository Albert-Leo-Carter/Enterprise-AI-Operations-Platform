package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
)

// PGStore implements Store against PostgreSQL 16 with per-transaction FORCE RLS binding.
type PGStore struct {
	pool *pgxpool.Pool
}

// NewPGStore initializes a pgxpool connection pool aligned with EAOP PG16 pool contracts.
func NewPGStore(ctx context.Context, databaseURL string, maxConns, minConns int32, maxConnLifetime, healthCheckPeriod time.Duration) (*PGStore, error) {
	cfg, err := pgxpool.ParseConfig(databaseURL)
	if err != nil {
		return nil, fmt.Errorf("parse DATABASE_URL: %w", err)
	}
	if maxConns > 0 {
		cfg.MaxConns = maxConns
	}
	if minConns >= 0 {
		cfg.MinConns = minConns
	}
	if maxConnLifetime > 0 {
		cfg.MaxConnLifetime = maxConnLifetime
	}
	if healthCheckPeriod > 0 {
		cfg.HealthCheckPeriod = healthCheckPeriod
	}
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		return nil, fmt.Errorf("connect pgxpool: %w", err)
	}
	return &PGStore{pool: pool}, nil
}

// Pool exposes the underlying pgxpool for live PG16 RLS/Append-Only integration tests.
func (s *PGStore) Pool() *pgxpool.Pool {
	return s.pool
}

func (s *PGStore) Ping(ctx context.Context) error {
	var one int
	return s.pool.QueryRow(ctx, "SELECT 1").Scan(&one)
}

func (s *PGStore) Close() {
	if s.pool != nil {
		s.pool.Close()
	}
}

// withRLSTx executes fn inside a short transaction with transaction-local PG16 RLS context applied.
func (s *PGStore) withRLSTx(ctx context.Context, scope TenantScope, fn func(tx pgx.Tx) error) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() {
		_ = tx.Rollback(ctx)
	}()

	tenantVal := ""
	if scope.TenantID != uuid.Nil {
		tenantVal = scope.TenantID.String()
	}
	hqVal := "false"
	if scope.IsHQSupervisory {
		hqVal = "true"
	}

	if _, err := tx.Exec(ctx, "SELECT set_config('app.current_tenant_id', $1, true), set_config('app.hq_supervisory_scope', $2, true)", tenantVal, hqVal); err != nil {
		return fmt.Errorf("apply PG16 RLS context: %w", err)
	}

	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func isUniqueViolation(err error) bool {
	var pgErr *pgconn.PgError
	return errors.As(err, &pgErr) && pgErr.Code == "23505"
}

func (s *PGStore) CreateConnector(ctx context.Context, scope TenantScope, c model.Connector) (model.Connector, error) {
	now := NowUTC()
	if c.ID == uuid.Nil {
		c.ID = uuid.New()
	}
	c.TenantID = scope.TenantID
	c.CreatedAt = now
	c.UpdatedAt = now
	if c.Config == nil {
		c.Config = map[string]any{}
	}
	cfgBytes, err := json.Marshal(c.Config)
	if err != nil {
		return model.Connector{}, err
	}

	err = s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		_, execErr := tx.Exec(ctx, `
			INSERT INTO datasync_connectors (
				id, tenant_id, name, protocol, endpoint, host_key_fingerprint_sha256,
				encrypted_credentials, config_json, enabled, created_by, created_at, updated_at
			) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
		`, c.ID, c.TenantID, c.Name, string(c.Protocol), c.Endpoint, c.HostKeyFingerprintSHA256,
			c.EncryptedCredentials, cfgBytes, c.Enabled, c.CreatedBy, c.CreatedAt, c.UpdatedAt)
		if isUniqueViolation(execErr) {
			return ErrConflict
		}
		return execErr
	})
	if err != nil {
		return model.Connector{}, err
	}
	c.HasCredentials = c.EncryptedCredentials != ""
	return c, nil
}

func (s *PGStore) ListConnectors(ctx context.Context, scope TenantScope) ([]model.Connector, error) {
	out := make([]model.Connector, 0)
	err := s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		rows, qErr := tx.Query(ctx, `
			SELECT id, tenant_id, name, protocol, endpoint, host_key_fingerprint_sha256,
			       encrypted_credentials, config_json, enabled, created_by, created_at, updated_at
			FROM datasync_connectors
			ORDER BY created_at DESC
		`)
		if qErr != nil {
			return qErr
		}
		defer rows.Close()
		for rows.Next() {
			c, scanErr := scanConnector(rows)
			if scanErr != nil {
				return scanErr
			}
			out = append(out, c)
		}
		return rows.Err()
	})
	return out, err
}

func (s *PGStore) GetConnector(ctx context.Context, scope TenantScope, id uuid.UUID) (model.Connector, error) {
	var c model.Connector
	err := s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		row := tx.QueryRow(ctx, `
			SELECT id, tenant_id, name, protocol, endpoint, host_key_fingerprint_sha256,
			       encrypted_credentials, config_json, enabled, created_by, created_at, updated_at
			FROM datasync_connectors
			WHERE id = $1
		`, id)
		var scanErr error
		c, scanErr = scanConnector(row)
		if errors.Is(scanErr, pgx.ErrNoRows) {
			return ErrNotFound
		}
		return scanErr
	})
	return c, err
}

func (s *PGStore) DeleteConnector(ctx context.Context, scope TenantScope, id uuid.UUID) error {
	return s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `DELETE FROM datasync_connectors WHERE id = $1`, id)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			return ErrNotFound
		}
		return nil
	})
}

func (s *PGStore) CreatePipeline(ctx context.Context, scope TenantScope, p model.Pipeline) (model.Pipeline, error) {
	now := NowUTC()
	if p.ID == uuid.Nil {
		p.ID = uuid.New()
	}
	p.TenantID = scope.TenantID
	p.CreatedAt = now
	p.UpdatedAt = now
	if p.DecimalFields == nil {
		p.DecimalFields = []string{}
	}
	decBytes, err := json.Marshal(p.DecimalFields)
	if err != nil {
		return model.Pipeline{}, err
	}

	err = s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		_, execErr := tx.Exec(ctx, `
			INSERT INTO datasync_pipelines (
				id, tenant_id, name, source_connector_id, target_connector_id,
				max_concurrency, channel_buffer_size, batch_size, max_payload_bytes,
				timeout_seconds, checkpoint_field, checkpoint_cursor, decimal_fields_json,
				enabled, created_by, created_at, updated_at
			) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17)
		`, p.ID, p.TenantID, p.Name, p.SourceConnectorID, p.TargetConnectorID,
			p.MaxConcurrency, p.ChannelBufferSize, p.BatchSize, p.MaxPayloadBytes,
			p.TimeoutSeconds, p.CheckpointField, p.CheckpointCursor, decBytes,
			p.Enabled, p.CreatedBy, p.CreatedAt, p.UpdatedAt)
		if isUniqueViolation(execErr) {
			return ErrConflict
		}
		return execErr
	})
	return p, err
}

func (s *PGStore) ListPipelines(ctx context.Context, scope TenantScope) ([]model.Pipeline, error) {
	out := make([]model.Pipeline, 0)
	err := s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		rows, qErr := tx.Query(ctx, `
			SELECT id, tenant_id, name, source_connector_id, target_connector_id,
			       max_concurrency, channel_buffer_size, batch_size, max_payload_bytes,
			       timeout_seconds, checkpoint_field, checkpoint_cursor, decimal_fields_json,
			       enabled, created_by, created_at, updated_at
			FROM datasync_pipelines
			ORDER BY created_at DESC
		`)
		if qErr != nil {
			return qErr
		}
		defer rows.Close()
		for rows.Next() {
			p, scanErr := scanPipeline(rows)
			if scanErr != nil {
				return scanErr
			}
			out = append(out, p)
		}
		return rows.Err()
	})
	return out, err
}

func (s *PGStore) GetPipeline(ctx context.Context, scope TenantScope, id uuid.UUID) (model.Pipeline, error) {
	var p model.Pipeline
	err := s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		row := tx.QueryRow(ctx, `
			SELECT id, tenant_id, name, source_connector_id, target_connector_id,
			       max_concurrency, channel_buffer_size, batch_size, max_payload_bytes,
			       timeout_seconds, checkpoint_field, checkpoint_cursor, decimal_fields_json,
			       enabled, created_by, created_at, updated_at
			FROM datasync_pipelines
			WHERE id = $1
		`, id)
		var scanErr error
		p, scanErr = scanPipeline(row)
		if errors.Is(scanErr, pgx.ErrNoRows) {
			return ErrNotFound
		}
		return scanErr
	})
	return p, err
}

func (s *PGStore) BeginOrGetSyncRun(ctx context.Context, scope TenantScope, run model.SyncRun) (model.SyncRun, bool, error) {
	if run.ID == uuid.Nil {
		run.ID = uuid.New()
	}
	run.TenantID = scope.TenantID
	run.StartedAt = NowUTC()
	run.Status = model.RunStatusRunning
	if run.DecimalChecksum == "" {
		run.DecimalChecksum = "0"
	}

	var result model.SyncRun
	var replayed bool

	err := s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		// Check existing idempotency key first within the transaction.
		row := tx.QueryRow(ctx, `
			SELECT id, tenant_id, pipeline_id, idempotency_key, payload_hash, status,
			       start_cursor, end_cursor, records_processed, bytes_processed, batches_completed,
			       decimal_checksum, error_code, error_message, triggered_by, trace_id, started_at, finished_at
			FROM datasync_sync_runs
			WHERE idempotency_key = $1
		`, run.IdempotencyKey)
		existing, scanErr := scanSyncRun(row)
		if scanErr == nil {
			if existing.PayloadHash != run.PayloadHash {
				return ErrIdempotencyConflict
			}
			result = existing
			replayed = true
			return nil
		}
		if !errors.Is(scanErr, pgx.ErrNoRows) {
			return scanErr
		}

		_, execErr := tx.Exec(ctx, `
			INSERT INTO datasync_sync_runs (
				id, tenant_id, pipeline_id, idempotency_key, payload_hash, status,
				start_cursor, end_cursor, records_processed, bytes_processed, batches_completed,
				decimal_checksum, error_code, error_message, triggered_by, trace_id, started_at, finished_at
			) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18)
		`, run.ID, run.TenantID, run.PipelineID, run.IdempotencyKey, run.PayloadHash, string(run.Status),
			run.StartCursor, run.EndCursor, run.RecordsProcessed, run.BytesProcessed, run.BatchesCompleted,
			run.DecimalChecksum, run.ErrorCode, run.ErrorMessage, run.TriggeredBy, run.TraceID, run.StartedAt, run.FinishedAt)
		if execErr != nil {
			if isUniqueViolation(execErr) {
				return ErrIdempotencyConflict
			}
			return execErr
		}
		result = run
		return nil
	})
	return result, replayed, err
}

func (s *PGStore) CompleteSyncRun(ctx context.Context, scope TenantScope, run model.SyncRun, advanceCheckpoint bool) (model.SyncRun, error) {
	now := NowUTC()
	run.FinishedAt = &now
	err := s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		_, execErr := tx.Exec(ctx, `
			UPDATE datasync_sync_runs
			SET status = $1, end_cursor = $2, records_processed = $3, bytes_processed = $4,
			    batches_completed = $5, decimal_checksum = $6, error_code = $7, error_message = $8,
			    finished_at = $9
			WHERE id = $10
		`, string(run.Status), run.EndCursor, run.RecordsProcessed, run.BytesProcessed,
			run.BatchesCompleted, run.DecimalChecksum, run.ErrorCode, run.ErrorMessage,
			run.FinishedAt, run.ID)
		if execErr != nil {
			return execErr
		}
		if advanceCheckpoint && run.EndCursor != "" {
			_, cpErr := tx.Exec(ctx, `
				UPDATE datasync_pipelines
				SET checkpoint_cursor = $1, updated_at = $2
				WHERE id = $3
			`, run.EndCursor, now, run.PipelineID)
			if cpErr != nil {
				return cpErr
			}
		}
		return nil
	})
	return run, err
}

func (s *PGStore) ListSyncRuns(ctx context.Context, scope TenantScope, pipelineID *uuid.UUID) ([]model.SyncRun, error) {
	out := make([]model.SyncRun, 0)
	err := s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		var (
			rows pgx.Rows
			qErr error
		)
		if pipelineID != nil {
			rows, qErr = tx.Query(ctx, `
				SELECT id, tenant_id, pipeline_id, idempotency_key, payload_hash, status,
				       start_cursor, end_cursor, records_processed, bytes_processed, batches_completed,
				       decimal_checksum, error_code, error_message, triggered_by, trace_id, started_at, finished_at
				FROM datasync_sync_runs
				WHERE pipeline_id = $1
				ORDER BY started_at DESC
			`, *pipelineID)
		} else {
			rows, qErr = tx.Query(ctx, `
				SELECT id, tenant_id, pipeline_id, idempotency_key, payload_hash, status,
				       start_cursor, end_cursor, records_processed, bytes_processed, batches_completed,
				       decimal_checksum, error_code, error_message, triggered_by, trace_id, started_at, finished_at
				FROM datasync_sync_runs
				ORDER BY started_at DESC
			`)
		}
		if qErr != nil {
			return qErr
		}
		defer rows.Close()
		for rows.Next() {
			r, scanErr := scanSyncRun(rows)
			if scanErr != nil {
				return scanErr
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

func (s *PGStore) GetSyncRun(ctx context.Context, scope TenantScope, id uuid.UUID) (model.SyncRun, error) {
	var run model.SyncRun
	err := s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		row := tx.QueryRow(ctx, `
			SELECT id, tenant_id, pipeline_id, idempotency_key, payload_hash, status,
			       start_cursor, end_cursor, records_processed, bytes_processed, batches_completed,
			       decimal_checksum, error_code, error_message, triggered_by, trace_id, started_at, finished_at
			FROM datasync_sync_runs
			WHERE id = $1
		`, id)
		var scanErr error
		run, scanErr = scanSyncRun(row)
		if errors.Is(scanErr, pgx.ErrNoRows) {
			return ErrNotFound
		}
		return scanErr
	})
	return run, err
}

func (s *PGStore) InsertSyncBatchLog(ctx context.Context, scope TenantScope, log model.SyncBatchLog) error {
	if log.ID == uuid.Nil {
		log.ID = uuid.New()
	}
	log.TenantID = scope.TenantID
	log.CreatedAt = NowUTC()
	return s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `
			INSERT INTO datasync_sync_batch_logs (
				id, tenant_id, run_id, pipeline_id, batch_seq, records_in_batch,
				bytes_in_batch, checkpoint_cursor, decimal_sum, status, trace_id, created_at
			) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
		`, log.ID, log.TenantID, log.RunID, log.PipelineID, log.BatchSeq, log.RecordsInBatch,
			log.BytesInBatch, log.CheckpointCursor, log.DecimalSum, log.Status, log.TraceID, log.CreatedAt)
		return err
	})
}

func (s *PGStore) ListSyncBatchLogs(ctx context.Context, scope TenantScope, runID uuid.UUID) ([]model.SyncBatchLog, error) {
	out := make([]model.SyncBatchLog, 0)
	err := s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		rows, qErr := tx.Query(ctx, `
			SELECT id, tenant_id, run_id, pipeline_id, batch_seq, records_in_batch,
			       bytes_in_batch, checkpoint_cursor, decimal_sum, status, trace_id, created_at
			FROM datasync_sync_batch_logs
			WHERE run_id = $1
			ORDER BY batch_seq ASC
		`, runID)
		if qErr != nil {
			return qErr
		}
		defer rows.Close()
		for rows.Next() {
			var b model.SyncBatchLog
			if err := rows.Scan(
				&b.ID, &b.TenantID, &b.RunID, &b.PipelineID, &b.BatchSeq, &b.RecordsInBatch,
				&b.BytesInBatch, &b.CheckpointCursor, &b.DecimalSum, &b.Status, &b.TraceID, &b.CreatedAt,
			); err != nil {
				return err
			}
			out = append(out, b)
		}
		return rows.Err()
	})
	return out, err
}

func (s *PGStore) InsertAuditEvent(ctx context.Context, scope TenantScope, ev model.AuditEvent) error {
	if ev.ID == uuid.Nil {
		ev.ID = uuid.New()
	}
	ev.TenantID = scope.TenantID
	ev.CreatedAt = NowUTC()
	if ev.Metadata == nil {
		ev.Metadata = map[string]any{}
	}
	metaBytes, err := json.Marshal(ev.Metadata)
	if err != nil {
		return err
	}
	return s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		_, execErr := tx.Exec(ctx, `
			INSERT INTO datasync_audit_events (
				id, tenant_id, event_type, resource_type, resource_id,
				actor_user_id, trace_id, metadata_json, created_at
			) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
		`, ev.ID, ev.TenantID, ev.EventType, ev.ResourceType, ev.ResourceID,
			ev.ActorUserID, ev.TraceID, metaBytes, ev.CreatedAt)
		return execErr
	})
}

func (s *PGStore) ListAuditEvents(ctx context.Context, scope TenantScope, limit int) ([]model.AuditEvent, error) {
	if limit <= 0 || limit > 500 {
		limit = 100
	}
	out := make([]model.AuditEvent, 0)
	err := s.withRLSTx(ctx, scope, func(tx pgx.Tx) error {
		rows, qErr := tx.Query(ctx, `
			SELECT id, tenant_id, event_type, resource_type, resource_id,
			       actor_user_id, trace_id, metadata_json, created_at
			FROM datasync_audit_events
			ORDER BY created_at DESC
			LIMIT $1
		`, limit)
		if qErr != nil {
			return qErr
		}
		defer rows.Close()
		for rows.Next() {
			var ev model.AuditEvent
			var metaBytes []byte
			if err := rows.Scan(
				&ev.ID, &ev.TenantID, &ev.EventType, &ev.ResourceType, &ev.ResourceID,
				&ev.ActorUserID, &ev.TraceID, &metaBytes, &ev.CreatedAt,
			); err != nil {
				return err
			}
			ev.Metadata = map[string]any{}
			if len(metaBytes) > 0 {
				_ = json.Unmarshal(metaBytes, &ev.Metadata)
			}
			out = append(out, ev)
		}
		return rows.Err()
	})
	return out, err
}

type rowScanner interface {
	Scan(dest ...any) error
}

func scanConnector(r rowScanner) (model.Connector, error) {
	var c model.Connector
	var proto string
	var cfgBytes []byte
	err := r.Scan(
		&c.ID, &c.TenantID, &c.Name, &proto, &c.Endpoint, &c.HostKeyFingerprintSHA256,
		&c.EncryptedCredentials, &cfgBytes, &c.Enabled, &c.CreatedBy, &c.CreatedAt, &c.UpdatedAt,
	)
	if err != nil {
		return model.Connector{}, err
	}
	c.Protocol = model.ConnectorProtocol(proto)
	c.HasCredentials = c.EncryptedCredentials != ""
	c.Config = map[string]any{}
	if len(cfgBytes) > 0 {
		_ = json.Unmarshal(cfgBytes, &c.Config)
	}
	return c, nil
}

func scanPipeline(r rowScanner) (model.Pipeline, error) {
	var p model.Pipeline
	var decBytes []byte
	err := r.Scan(
		&p.ID, &p.TenantID, &p.Name, &p.SourceConnectorID, &p.TargetConnectorID,
		&p.MaxConcurrency, &p.ChannelBufferSize, &p.BatchSize, &p.MaxPayloadBytes,
		&p.TimeoutSeconds, &p.CheckpointField, &p.CheckpointCursor, &decBytes,
		&p.Enabled, &p.CreatedBy, &p.CreatedAt, &p.UpdatedAt,
	)
	if err != nil {
		return model.Pipeline{}, err
	}
	p.DecimalFields = []string{}
	if len(decBytes) > 0 {
		_ = json.Unmarshal(decBytes, &p.DecimalFields)
	}
	return p, nil
}

func scanSyncRun(r rowScanner) (model.SyncRun, error) {
	var run model.SyncRun
	var status string
	err := r.Scan(
		&run.ID, &run.TenantID, &run.PipelineID, &run.IdempotencyKey, &run.PayloadHash, &status,
		&run.StartCursor, &run.EndCursor, &run.RecordsProcessed, &run.BytesProcessed, &run.BatchesCompleted,
		&run.DecimalChecksum, &run.ErrorCode, &run.ErrorMessage, &run.TriggeredBy, &run.TraceID,
		&run.StartedAt, &run.FinishedAt,
	)
	if err != nil {
		return model.SyncRun{}, err
	}
	run.Status = model.SyncRunStatus(status)
	return run, nil
}
