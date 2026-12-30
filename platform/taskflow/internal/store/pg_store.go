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

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/model"
)

// PGStore implements Store backed by PostgreSQL 16 with per-transaction FORCE RLS binding.
type PGStore struct {
	pool *pgxpool.Pool
}

// NewPGStore initializes a pgxpool.Pool with EAOP connection pool guardrails.
func NewPGStore(ctx context.Context, databaseURL string, maxConns, minConns int32) (*PGStore, error) {
	cfg, err := pgxpool.ParseConfig(databaseURL)
	if err != nil {
		return nil, fmt.Errorf("parse database URL: %w", err)
	}
	if maxConns <= 0 {
		maxConns = 20
	}
	if minConns < 0 {
		minConns = 2
	}
	cfg.MaxConns = maxConns
	cfg.MinConns = minConns
	cfg.MaxConnLifetime = 30 * time.Minute
	cfg.MaxConnIdleTime = 5 * time.Minute
	cfg.HealthCheckPeriod = 30 * time.Second

	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		return nil, fmt.Errorf("create pgxpool: %w", err)
	}
	return &PGStore{pool: pool}, nil
}

// Pool exposes the underlying pool for integration testing.
func (s *PGStore) Pool() *pgxpool.Pool {
	return s.pool
}

// Ping verifies PostgreSQL 16 connectivity via SELECT 1.
func (s *PGStore) Ping(ctx context.Context) error {
	var one int
	return s.pool.QueryRow(ctx, "SELECT 1").Scan(&one)
}

// Close closes the connection pool.
func (s *PGStore) Close() {
	if s.pool != nil {
		s.pool.Close()
	}
}

// withRLSTx opens a short transaction, binds transaction-local PG16 FORCE RLS settings,
// executes fn, and commits or rolls back immediately.
func (s *PGStore) withRLSTx(ctx context.Context, scope RLSScope, readOnly bool, fn func(tx pgx.Tx) error) error {
	if !readOnly && scope.IsHQSupervisory {
		return ErrHQReadOnly
	}
	txOpts := pgx.TxOptions{}
	if readOnly {
		txOpts.AccessMode = pgx.ReadOnly
	}
	tx, err := s.pool.BeginTx(ctx, txOpts)
	if err != nil {
		return err
	}
	defer func() {
		_ = tx.Rollback(ctx)
	}()

	hqVal := "false"
	if scope.IsHQSupervisory {
		hqVal = "true"
	}
	if _, err := tx.Exec(ctx,
		"SELECT set_config('app.current_tenant_id', $1, true), set_config('app.hq_supervisory_scope', $2, true)",
		scope.TenantID.String(), hqVal,
	); err != nil {
		return fmt.Errorf("bind PG16 RLS context: %w", err)
	}

	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func normalizeJSON(raw json.RawMessage) []byte {
	if len(raw) == 0 {
		return []byte(`{}`)
	}
	return raw
}

func isUniqueViolation(err error) bool {
	var pgErr *pgconn.PgError
	return errors.As(err, &pgErr) && pgErr.Code == "23505"
}

func (s *PGStore) CreateJob(ctx context.Context, scope RLSScope, job model.Job) (model.Job, error) {
	if job.ID == uuid.Nil {
		job.ID = uuid.New()
	}
	now := time.Now().UTC()
	job.TenantID = scope.TenantID
	job.CreatedAt = now
	job.UpdatedAt = now
	if job.HTTPMethod == "" {
		job.HTTPMethod = "POST"
	}

	err := s.withRLSTx(ctx, scope, false, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `
			INSERT INTO tf_jobs (
				id, tenant_id, name, description, schedule_type, cron_expr, dag_spec_json,
				executor_type, target_url, http_method, headers_json, payload_json,
				max_retries, retry_backoff_seconds, timeout_seconds, max_concurrency,
				enabled, next_run_at, created_by, created_at, updated_at
			) VALUES (
				$1, $2, $3, $4, $5, $6, $7,
				$8, $9, $10, $11, $12,
				$13, $14, $15, $16,
				$17, $18, $19, $20, $21
			)`,
			job.ID, job.TenantID, job.Name, job.Description, job.ScheduleType, job.CronExpr, normalizeJSON(job.DAGSpec),
			job.ExecutorType, job.TargetURL, job.HTTPMethod, normalizeJSON(job.Headers), normalizeJSON(job.Payload),
			job.MaxRetries, job.RetryBackoffSeconds, job.TimeoutSeconds, job.MaxConcurrency,
			job.Enabled, job.NextRunAt, job.CreatedBy, job.CreatedAt, job.UpdatedAt,
		)
		if isUniqueViolation(err) {
			return fmt.Errorf("%w: job name %q already exists in tenant", ErrConflict, job.Name)
		}
		return err
	})
	return job, err
}

func scanJob(row pgx.Row) (model.Job, error) {
	var j model.Job
	var dagBytes, headersBytes, payloadBytes []byte
	err := row.Scan(
		&j.ID, &j.TenantID, &j.Name, &j.Description, &j.ScheduleType, &j.CronExpr, &dagBytes,
		&j.ExecutorType, &j.TargetURL, &j.HTTPMethod, &headersBytes, &payloadBytes,
		&j.MaxRetries, &j.RetryBackoffSeconds, &j.TimeoutSeconds, &j.MaxConcurrency,
		&j.Enabled, &j.NextRunAt, &j.CreatedBy, &j.CreatedAt, &j.UpdatedAt,
	)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return model.Job{}, ErrNotFound
		}
		return model.Job{}, err
	}
	j.DAGSpec = json.RawMessage(dagBytes)
	j.Headers = json.RawMessage(headersBytes)
	j.Payload = json.RawMessage(payloadBytes)
	return j, nil
}

func (s *PGStore) GetJob(ctx context.Context, scope RLSScope, jobID uuid.UUID) (model.Job, error) {
	var out model.Job
	err := s.withRLSTx(ctx, scope, true, func(tx pgx.Tx) error {
		row := tx.QueryRow(ctx, `
			SELECT id, tenant_id, name, description, schedule_type, cron_expr, dag_spec_json,
			       executor_type, target_url, http_method, headers_json, payload_json,
			       max_retries, retry_backoff_seconds, timeout_seconds, max_concurrency,
			       enabled, next_run_at, created_by, created_at, updated_at
			FROM tf_jobs
			WHERE id = $1`, jobID)
		var scanErr error
		out, scanErr = scanJob(row)
		return scanErr
	})
	return out, err
}

func (s *PGStore) ListJobs(ctx context.Context, scope RLSScope, limit int) ([]model.Job, error) {
	if limit <= 0 || limit > 200 {
		limit = 50
	}
	var out []model.Job
	err := s.withRLSTx(ctx, scope, true, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `
			SELECT id, tenant_id, name, description, schedule_type, cron_expr, dag_spec_json,
			       executor_type, target_url, http_method, headers_json, payload_json,
			       max_retries, retry_backoff_seconds, timeout_seconds, max_concurrency,
			       enabled, next_run_at, created_by, created_at, updated_at
			FROM tf_jobs
			ORDER BY created_at DESC
			LIMIT $1`, limit)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			j, err := scanJob(rows)
			if err != nil {
				return err
			}
			out = append(out, j)
		}
		return rows.Err()
	})
	if out == nil {
		out = []model.Job{}
	}
	return out, err
}

func (s *PGStore) UpdateJobEnabled(ctx context.Context, scope RLSScope, jobID uuid.UUID, enabled bool) (model.Job, error) {
	var out model.Job
	err := s.withRLSTx(ctx, scope, false, func(tx pgx.Tx) error {
		row := tx.QueryRow(ctx, `
			UPDATE tf_jobs
			SET enabled = $2, updated_at = NOW()
			WHERE id = $1
			RETURNING id, tenant_id, name, description, schedule_type, cron_expr, dag_spec_json,
			          executor_type, target_url, http_method, headers_json, payload_json,
			          max_retries, retry_backoff_seconds, timeout_seconds, max_concurrency,
			          enabled, next_run_at, created_by, created_at, updated_at`,
			jobID, enabled)
		var scanErr error
		out, scanErr = scanJob(row)
		return scanErr
	})
	return out, err
}

func scanRun(row pgx.Row) (model.Run, error) {
	var r model.Run
	var payloadBytes, resultBytes []byte
	var redrivenStr *string
	err := row.Scan(
		&r.ID, &r.TenantID, &r.JobID, &r.TriggerType, &r.Status,
		&r.IdempotencyKey, &r.RequestHash, &payloadBytes, &r.Attempt, &r.MaxRetries,
		&r.FencingToken, &r.LeaseOwner, &r.ScheduledFor, &r.StartedAt, &r.FinishedAt,
		&r.NextRetryAt, &r.LastError, &resultBytes, &redrivenStr, &r.TraceID,
		&r.CreatedBy, &r.CreatedAt, &r.UpdatedAt,
	)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return model.Run{}, ErrNotFound
		}
		return model.Run{}, err
	}
	r.Payload = json.RawMessage(payloadBytes)
	r.ResultSummary = json.RawMessage(resultBytes)
	if redrivenStr != nil && *redrivenStr != "" {
		if id, parseErr := uuid.Parse(*redrivenStr); parseErr == nil {
			r.RedrivenFromDLQID = &id
		}
	}
	return r, nil
}

const runSelectCols = `
	id, tenant_id, job_id, trigger_type, status,
	idempotency_key, request_hash, payload_json, attempt, max_retries,
	fencing_token, lease_owner, scheduled_for, started_at, finished_at,
	next_retry_at, last_error, result_summary_json, redriven_from_dlq_id::text, trace_id,
	created_by, created_at, updated_at`

func (s *PGStore) CreateRunIdempotent(ctx context.Context, scope RLSScope, run model.Run) (CreateRunResult, error) {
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

	var result CreateRunResult
	err := s.withRLSTx(ctx, scope, false, func(tx pgx.Tx) error {
		if run.IdempotencyKey != nil && *run.IdempotencyKey != "" {
			existing, err := scanRun(tx.QueryRow(ctx,
				`SELECT `+runSelectCols+` FROM tf_runs WHERE tenant_id = $1 AND idempotency_key = $2`,
				scope.TenantID, *run.IdempotencyKey,
			))
			if err == nil {
				if existing.RequestHash != run.RequestHash {
					return ErrIdempotencyConflict
				}
				result = CreateRunResult{Run: existing, Replayed: true}
				return nil
			}
			if !errors.Is(err, ErrNotFound) {
				return err
			}
		}

		_, err := tx.Exec(ctx, `
			INSERT INTO tf_runs (
				id, tenant_id, job_id, trigger_type, status,
				idempotency_key, request_hash, payload_json, attempt, max_retries,
				fencing_token, lease_owner, scheduled_for, started_at, finished_at,
				next_retry_at, last_error, result_summary_json, redriven_from_dlq_id, trace_id,
				created_by, created_at, updated_at
			) VALUES (
				$1, $2, $3, $4, $5,
				$6, $7, $8, $9, $10,
				$11, $12, $13, $14, $15,
				$16, $17, $18, $19, $20,
				$21, $22, $23
			)`,
			run.ID, run.TenantID, run.JobID, run.TriggerType, run.Status,
			run.IdempotencyKey, run.RequestHash, normalizeJSON(run.Payload), run.Attempt, run.MaxRetries,
			run.FencingToken, run.LeaseOwner, run.ScheduledFor, run.StartedAt, run.FinishedAt,
			run.NextRetryAt, run.LastError, normalizeJSON(run.ResultSummary), run.RedrivenFromDLQID, run.TraceID,
			run.CreatedBy, run.CreatedAt, run.UpdatedAt,
		)
		if isUniqueViolation(err) && run.IdempotencyKey != nil {
			return ErrIdempotencyConflict
		}
		if err != nil {
			return err
		}

		_, err = tx.Exec(ctx, `
			INSERT INTO tf_execution_logs (id, tenant_id, job_id, run_id, attempt, fencing_token, event_type, message, metadata_json, trace_id, created_at)
			VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)`,
			uuid.New(), run.TenantID, run.JobID, run.ID, run.Attempt, run.FencingToken,
			"DISPATCHED", "Run enqueued for distributed execution", []byte(`{}`), run.TraceID, now,
		)
		if err != nil {
			return err
		}

		result = CreateRunResult{Run: run, Replayed: false}
		return nil
	})
	return result, err
}

func (s *PGStore) GetRun(ctx context.Context, scope RLSScope, runID uuid.UUID) (model.Run, error) {
	var out model.Run
	err := s.withRLSTx(ctx, scope, true, func(tx pgx.Tx) error {
		var scanErr error
		out, scanErr = scanRun(tx.QueryRow(ctx, `SELECT `+runSelectCols+` FROM tf_runs WHERE id = $1`, runID))
		return scanErr
	})
	return out, err
}

func (s *PGStore) ListRuns(ctx context.Context, scope RLSScope, jobID *uuid.UUID, status string, limit int) ([]model.Run, error) {
	if limit <= 0 || limit > 200 {
		limit = 50
	}
	var out []model.Run
	err := s.withRLSTx(ctx, scope, true, func(tx pgx.Tx) error {
		query := `SELECT ` + runSelectCols + ` FROM tf_runs WHERE 1=1`
		args := []any{}
		idx := 1
		if jobID != nil {
			query += fmt.Sprintf(" AND job_id = $%d", idx)
			args = append(args, *jobID)
			idx++
		}
		if status != "" {
			query += fmt.Sprintf(" AND status = $%d", idx)
			args = append(args, status)
			idx++
		}
		query += fmt.Sprintf(" ORDER BY created_at DESC LIMIT $%d", idx)
		args = append(args, limit)

		rows, err := tx.Query(ctx, query, args...)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			r, err := scanRun(rows)
			if err != nil {
				return err
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	if out == nil {
		out = []model.Run{}
	}
	return out, err
}

func (s *PGStore) GetRunMaxFencingToken(ctx context.Context, scope RLSScope, runID uuid.UUID) (int64, error) {
	var maxFence int64
	err := s.withRLSTx(ctx, scope, true, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT COALESCE(fencing_token, 0) FROM tf_runs WHERE id = $1`, runID).Scan(&maxFence)
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return 0, ErrNotFound
	}
	return maxFence, err
}

func (s *PGStore) MarkRunRunning(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, leaseOwner string, attempt int, traceID string) (model.Run, error) {
	var out model.Run
	err := s.withRLSTx(ctx, scope, false, func(tx pgx.Tx) error {
		now := time.Now().UTC()
		row := tx.QueryRow(ctx, `
			UPDATE tf_runs
			SET status = 'RUNNING',
			    fencing_token = $2,
			    lease_owner = $3,
			    attempt = $4,
			    started_at = COALESCE(started_at, $5),
			    updated_at = $5
			WHERE id = $1
			  AND fencing_token < $2
			  AND status IN ('PENDING', 'RETRY_WAIT')
			RETURNING `+runSelectCols,
			runID, fencingToken, leaseOwner, attempt, now,
		)
		var scanErr error
		out, scanErr = scanRun(row)
		if errors.Is(scanErr, ErrNotFound) {
			return ErrFencingTokenStale
		}
		if scanErr != nil {
			return scanErr
		}
		_, err := tx.Exec(ctx, `
			INSERT INTO tf_execution_logs (id, tenant_id, job_id, run_id, attempt, fencing_token, event_type, message, metadata_json, trace_id, created_at)
			VALUES ($1, $2, $3, $4, $5, $6, 'STARTED', $7, $8, $9, $10)`,
			uuid.New(), out.TenantID, out.JobID, out.ID, attempt, fencingToken,
			fmt.Sprintf("Worker %s acquired lease and started attempt %d", leaseOwner, attempt),
			[]byte(`{}`), traceID, now,
		)
		return err
	})
	return out, err
}

func (s *PGStore) CompleteRunSuccess(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, resultSummary json.RawMessage, traceID string) (model.Run, error) {
	var out model.Run
	err := s.withRLSTx(ctx, scope, false, func(tx pgx.Tx) error {
		now := time.Now().UTC()
		row := tx.QueryRow(ctx, `
			UPDATE tf_runs
			SET status = 'SUCCEEDED',
			    finished_at = $3,
			    last_error = '',
			    result_summary_json = $4,
			    updated_at = $3
			WHERE id = $1
			  AND fencing_token = $2
			  AND status = 'RUNNING'
			RETURNING `+runSelectCols,
			runID, fencingToken, now, normalizeJSON(resultSummary),
		)
		var scanErr error
		out, scanErr = scanRun(row)
		if errors.Is(scanErr, ErrNotFound) {
			return ErrFencingTokenStale
		}
		if scanErr != nil {
			return scanErr
		}
		_, err := tx.Exec(ctx, `
			INSERT INTO tf_execution_logs (id, tenant_id, job_id, run_id, attempt, fencing_token, event_type, message, metadata_json, trace_id, created_at)
			VALUES ($1, $2, $3, $4, $5, $6, 'SUCCEEDED', 'Run completed successfully', $7, $8, $9)`,
			uuid.New(), out.TenantID, out.JobID, out.ID, out.Attempt, fencingToken,
			normalizeJSON(resultSummary), traceID, now,
		)
		return err
	})
	return out, err
}

func (s *PGStore) ScheduleRunRetry(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, nextRetryAt time.Time, errMsg string, traceID string) (model.Run, error) {
	var out model.Run
	err := s.withRLSTx(ctx, scope, false, func(tx pgx.Tx) error {
		now := time.Now().UTC()
		row := tx.QueryRow(ctx, `
			UPDATE tf_runs
			SET status = 'RETRY_WAIT',
			    next_retry_at = $3,
			    last_error = $4,
			    updated_at = $5
			WHERE id = $1
			  AND fencing_token = $2
			  AND status = 'RUNNING'
			RETURNING `+runSelectCols,
			runID, fencingToken, nextRetryAt.UTC(), errMsg, now,
		)
		var scanErr error
		out, scanErr = scanRun(row)
		if errors.Is(scanErr, ErrNotFound) {
			return ErrFencingTokenStale
		}
		if scanErr != nil {
			return scanErr
		}
		_, err := tx.Exec(ctx, `
			INSERT INTO tf_execution_logs (id, tenant_id, job_id, run_id, attempt, fencing_token, event_type, message, metadata_json, trace_id, created_at)
			VALUES ($1, $2, $3, $4, $5, $6, 'RETRY_SCHEDULED', $7, $8, $9, $10)`,
			uuid.New(), out.TenantID, out.JobID, out.ID, out.Attempt, fencingToken,
			errMsg, []byte(`{}`), traceID, now,
		)
		return err
	})
	return out, err
}

func (s *PGStore) MoveRunToDLQ(ctx context.Context, scope RLSScope, runID uuid.UUID, fencingToken int64, errMsg string, actorUserID uuid.UUID, traceID string) (model.Run, model.DeadLetter, error) {
	var outRun model.Run
	var outDLQ model.DeadLetter
	err := s.withRLSTx(ctx, scope, false, func(tx pgx.Tx) error {
		now := time.Now().UTC()
		row := tx.QueryRow(ctx, `
			UPDATE tf_runs
			SET status = 'DEAD_LETTERED',
			    finished_at = $3,
			    last_error = $4,
			    updated_at = $3
			WHERE id = $1
			  AND fencing_token = $2
			  AND status = 'RUNNING'
			RETURNING `+runSelectCols,
			runID, fencingToken, now, errMsg,
		)
		var scanErr error
		outRun, scanErr = scanRun(row)
		if errors.Is(scanErr, ErrNotFound) {
			return ErrFencingTokenStale
		}
		if scanErr != nil {
			return scanErr
		}

		outDLQ = model.DeadLetter{
			ID:           uuid.New(),
			TenantID:     outRun.TenantID,
			JobID:        outRun.JobID,
			RunID:        outRun.ID,
			Payload:      outRun.Payload,
			ErrorMessage: errMsg,
			Attempts:     outRun.Attempt,
			Status:       model.DLQStatusPendingRedrive,
			CreatedAt:    now,
			UpdatedAt:    now,
		}
		_, err := tx.Exec(ctx, `
			INSERT INTO tf_dead_letters (id, tenant_id, job_id, run_id, payload_json, error_message, attempts, status, created_at, updated_at)
			VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)`,
			outDLQ.ID, outDLQ.TenantID, outDLQ.JobID, outDLQ.RunID, normalizeJSON(outDLQ.Payload),
			outDLQ.ErrorMessage, outDLQ.Attempts, outDLQ.Status, now, now,
		)
		if err != nil {
			return err
		}

		_, err = tx.Exec(ctx, `
			INSERT INTO tf_execution_logs (id, tenant_id, job_id, run_id, attempt, fencing_token, event_type, message, metadata_json, trace_id, created_at)
			VALUES ($1, $2, $3, $4, $5, $6, 'DEAD_LETTERED', $7, $8, $9, $10)`,
			uuid.New(), outRun.TenantID, outRun.JobID, outRun.ID, outRun.Attempt, fencingToken,
			errMsg, []byte(`{}`), traceID, now,
		)
		if err != nil {
			return err
		}

		_, err = tx.Exec(ctx, `
			INSERT INTO tf_dlq_audit_logs (id, tenant_id, dlq_id, run_id, action, actor_user_id, reason, trace_id, created_at)
			VALUES ($1, $2, $3, $4, 'ENQUEUED', $5, $6, $7, $8)`,
			uuid.New(), outDLQ.TenantID, outDLQ.ID, outDLQ.RunID, actorUserID,
			"Retries exhausted; moved to dead letter queue", traceID, now,
		)
		return err
	})
	return outRun, outDLQ, err
}

func (s *PGStore) CancelRun(ctx context.Context, scope RLSScope, runID uuid.UUID, traceID string) (model.Run, error) {
	var out model.Run
	err := s.withRLSTx(ctx, scope, false, func(tx pgx.Tx) error {
		now := time.Now().UTC()
		row := tx.QueryRow(ctx, `
			UPDATE tf_runs
			SET status = 'CANCELLED',
			    finished_at = $2,
			    updated_at = $2
			WHERE id = $1
			  AND status IN ('PENDING', 'RETRY_WAIT', 'RUNNING')
			RETURNING `+runSelectCols,
			runID, now,
		)
		var scanErr error
		out, scanErr = scanRun(row)
		if scanErr != nil {
			return scanErr
		}
		_, err := tx.Exec(ctx, `
			INSERT INTO tf_execution_logs (id, tenant_id, job_id, run_id, attempt, fencing_token, event_type, message, metadata_json, trace_id, created_at)
			VALUES ($1, $2, $3, $4, $5, $6, 'CANCELLED', 'Run cancelled by operator', $7, $8, $9)`,
			uuid.New(), out.TenantID, out.JobID, out.ID, out.Attempt, out.FencingToken,
			[]byte(`{}`), traceID, now,
		)
		return err
	})
	return out, err
}

func (s *PGStore) ListExecutionLogs(ctx context.Context, scope RLSScope, runID uuid.UUID, limit int) ([]model.ExecutionLog, error) {
	if limit <= 0 || limit > 200 {
		limit = 50
	}
	var out []model.ExecutionLog
	err := s.withRLSTx(ctx, scope, true, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `
			SELECT id, tenant_id, job_id, run_id, attempt, fencing_token, event_type, message, metadata_json, trace_id, created_at
			FROM tf_execution_logs
			WHERE run_id = $1
			ORDER BY created_at ASC
			LIMIT $2`, runID, limit)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var l model.ExecutionLog
			var metaBytes []byte
			if err := rows.Scan(&l.ID, &l.TenantID, &l.JobID, &l.RunID, &l.Attempt, &l.FencingToken, &l.EventType, &l.Message, &metaBytes, &l.TraceID, &l.CreatedAt); err != nil {
				return err
			}
			l.Metadata = json.RawMessage(metaBytes)
			out = append(out, l)
		}
		return rows.Err()
	})
	if out == nil {
		out = []model.ExecutionLog{}
	}
	return out, err
}

func scanDeadLetter(row pgx.Row) (model.DeadLetter, error) {
	var d model.DeadLetter
	var payloadBytes []byte
	var redrivenRunStr, redrivenByStr *string
	err := row.Scan(
		&d.ID, &d.TenantID, &d.JobID, &d.RunID, &payloadBytes,
		&d.ErrorMessage, &d.Attempts, &d.Status,
		&redrivenRunStr, &redrivenByStr, &d.RedrivenAt,
		&d.CreatedAt, &d.UpdatedAt,
	)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return model.DeadLetter{}, ErrNotFound
		}
		return model.DeadLetter{}, err
	}
	d.Payload = json.RawMessage(payloadBytes)
	if redrivenRunStr != nil && *redrivenRunStr != "" {
		if id, e := uuid.Parse(*redrivenRunStr); e == nil {
			d.RedrivenRunID = &id
		}
	}
	if redrivenByStr != nil && *redrivenByStr != "" {
		if id, e := uuid.Parse(*redrivenByStr); e == nil {
			d.RedrivenBy = &id
		}
	}
	return d, nil
}

const dlqSelectCols = `
	id, tenant_id, job_id, run_id, payload_json,
	error_message, attempts, status,
	redriven_run_id::text, redriven_by::text, redriven_at,
	created_at, updated_at`

func (s *PGStore) ListDeadLetters(ctx context.Context, scope RLSScope, status string, limit int) ([]model.DeadLetter, error) {
	if limit <= 0 || limit > 200 {
		limit = 50
	}
	var out []model.DeadLetter
	err := s.withRLSTx(ctx, scope, true, func(tx pgx.Tx) error {
		query := `SELECT ` + dlqSelectCols + ` FROM tf_dead_letters`
		args := []any{}
		if status != "" {
			query += ` WHERE status = $1 ORDER BY created_at DESC LIMIT $2`
			args = append(args, status, limit)
		} else {
			query += ` ORDER BY created_at DESC LIMIT $1`
			args = append(args, limit)
		}
		rows, err := tx.Query(ctx, query, args...)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			d, err := scanDeadLetter(rows)
			if err != nil {
				return err
			}
			out = append(out, d)
		}
		return rows.Err()
	})
	if out == nil {
		out = []model.DeadLetter{}
	}
	return out, err
}

func (s *PGStore) RedriveDeadLetter(ctx context.Context, scope RLSScope, dlqID uuid.UUID, actorUserID uuid.UUID, reason string, traceID string) (model.DeadLetter, model.Run, error) {
	var outDLQ model.DeadLetter
	var newRun model.Run
	err := s.withRLSTx(ctx, scope, false, func(tx pgx.Tx) error {
		dlq, err := scanDeadLetter(tx.QueryRow(ctx, `SELECT `+dlqSelectCols+` FROM tf_dead_letters WHERE id = $1 FOR UPDATE`, dlqID))
		if err != nil {
			return err
		}
		if dlq.Status != model.DLQStatusPendingRedrive {
			return ErrDLQAlreadyRedriven
		}

		job, err := scanJob(tx.QueryRow(ctx, `
			SELECT id, tenant_id, name, description, schedule_type, cron_expr, dag_spec_json,
			       executor_type, target_url, http_method, headers_json, payload_json,
			       max_retries, retry_backoff_seconds, timeout_seconds, max_concurrency,
			       enabled, next_run_at, created_by, created_at, updated_at
			FROM tf_jobs WHERE id = $1`, dlq.JobID))
		if err != nil {
			return err
		}

		now := time.Now().UTC()
		newRunID := uuid.New()
		newRun = model.Run{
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

		_, err = tx.Exec(ctx, `
			INSERT INTO tf_runs (
				id, tenant_id, job_id, trigger_type, status,
				payload_json, attempt, max_retries, fencing_token, lease_owner,
				scheduled_for, last_error, result_summary_json, redriven_from_dlq_id, trace_id,
				created_by, created_at, updated_at
			) VALUES (
				$1, $2, $3, $4, $5,
				$6, $7, $8, $9, '',
				$10, '', '{}'::jsonb, $11, $12,
				$13, $14, $15
			)`,
			newRun.ID, newRun.TenantID, newRun.JobID, newRun.TriggerType, newRun.Status,
			normalizeJSON(newRun.Payload), newRun.Attempt, newRun.MaxRetries, newRun.FencingToken,
			newRun.ScheduledFor, newRun.RedrivenFromDLQID, newRun.TraceID,
			newRun.CreatedBy, now, now,
		)
		if err != nil {
			return err
		}

		outDLQ, err = scanDeadLetter(tx.QueryRow(ctx, `
			UPDATE tf_dead_letters
			SET status = 'REDRIVEN',
			    redriven_run_id = $2,
			    redriven_by = $3,
			    redriven_at = $4,
			    updated_at = $4
			WHERE id = $1
			RETURNING `+dlqSelectCols,
			dlq.ID, newRunID, actorUserID, now,
		))
		if err != nil {
			return err
		}

		_, err = tx.Exec(ctx, `
			INSERT INTO tf_dlq_audit_logs (id, tenant_id, dlq_id, run_id, action, actor_user_id, target_run_id, reason, trace_id, created_at)
			VALUES ($1, $2, $3, $4, 'REDRIVEN', $5, $6, $7, $8, $9)`,
			uuid.New(), dlq.TenantID, dlq.ID, dlq.RunID, actorUserID, newRunID, reason, traceID, now,
		)
		return err
	})
	return outDLQ, newRun, err
}
