package executor

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"sync"
	"time"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/coordinator"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/metrics"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/security"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/store"
)

// DispatchItem is submitted to the bounded goroutine worker pool.
type DispatchItem struct {
	TenantID    uuid.UUID
	JobID       uuid.UUID
	RunID       uuid.UUID
	ActorUserID uuid.UUID
	TraceID     string
}

// WorkerPool executes TaskFlow runs concurrently with bounded goroutines,
// distributed Redis leases, heartbeat renewal, short DB transactions, exponential backoff, and DLQ.
type WorkerPool struct {
	store                store.Store
	coord                coordinator.Coordinator
	exec                 Executor
	logger               *slog.Logger
	workerID             string
	workerCount          int
	leaseTTLSeconds      int
	maxTenantConcurrency int
	maxJobConcurrency    int

	queue  chan DispatchItem
	wg     sync.WaitGroup
	ctx    context.Context
	cancel context.CancelFunc
}

// NewWorkerPool constructs a bounded worker pool.
func NewWorkerPool(
	st store.Store,
	coord coordinator.Coordinator,
	exec Executor,
	logger *slog.Logger,
	workerID string,
	workerCount int,
	queueSize int,
	leaseTTLSeconds int,
	maxTenantConcurrency int,
	maxJobConcurrency int,
) *WorkerPool {
	if workerCount < 1 {
		workerCount = 4
	}
	if queueSize < 16 {
		queueSize = 64
	}
	if leaseTTLSeconds < 5 {
		leaseTTLSeconds = 30
	}
	if logger == nil {
		logger = slog.Default()
	}
	ctx, cancel := context.WithCancel(context.Background())
	return &WorkerPool{
		store:                st,
		coord:                coord,
		exec:                 exec,
		logger:               logger,
		workerID:             workerID,
		workerCount:          workerCount,
		leaseTTLSeconds:      leaseTTLSeconds,
		maxTenantConcurrency: maxTenantConcurrency,
		maxJobConcurrency:    maxJobConcurrency,
		queue:                make(chan DispatchItem, queueSize),
		ctx:                  ctx,
		cancel:               cancel,
	}
}

// Start spawns the bounded worker goroutines.
func (p *WorkerPool) Start() {
	for i := 0; i < p.workerCount; i++ {
		workerName := fmt.Sprintf("%s-w%d", p.workerID, i+1)
		p.wg.Add(1)
		go p.workerLoop(workerName)
	}
}

// Enqueue submits a run into the bounded queue without blocking indefinitely.
func (p *WorkerPool) Enqueue(item DispatchItem) error {
	select {
	case p.queue <- item:
		return nil
	default:
		return errors.New("worker pool queue is saturated")
	}
}

// Stop cancels background workers and waits for active runs to finish cleanly.
func (p *WorkerPool) Stop() {
	p.cancel()
	p.wg.Wait()
}

func (p *WorkerPool) workerLoop(workerName string) {
	defer p.wg.Done()
	for {
		select {
		case <-p.ctx.Done():
			return
		case item := <-p.queue:
			metrics.ActiveWorkers.Inc()
			p.processItem(p.ctx, workerName, item)
			metrics.ActiveWorkers.Dec()
		}
	}
}

// ExecuteOne executes a single DispatchItem synchronously (also exposed for deterministic tests).
func (p *WorkerPool) ExecuteOne(ctx context.Context, workerName string, item DispatchItem) error {
	return p.processItem(ctx, workerName, item)
}

func (p *WorkerPool) processItem(ctx context.Context, workerName string, item DispatchItem) error {
	scope := store.RLSScope{TenantID: item.TenantID, IsHQSupervisory: false}

	// Short Read Tx: load job, run, and fencing floor from PG16.
	job, err := p.store.GetJob(ctx, scope, item.JobID)
	if err != nil {
		return err
	}
	run, err := p.store.GetRun(ctx, scope, item.RunID)
	if err != nil {
		return err
	}
	if run.Status == model.RunStatusCancelled || run.Status == model.RunStatusSucceeded || run.Status == model.RunStatusDeadLettered {
		return nil
	}

	if cancelled, cErr := p.coord.IsCancelSignalled(ctx, run.ID); cErr == nil && cancelled {
		_, _ = p.store.CancelRun(ctx, scope, run.ID, item.TraceID)
		metrics.RunsTotal.WithLabelValues(model.RunStatusCancelled).Inc()
		return nil
	}

	jobCap := job.MaxConcurrency
	if jobCap <= 0 {
		jobCap = p.maxJobConcurrency
	}

	// Acquire distributed Redis Lua lease with monotonic fencing token floored by PG16 value.
	lease, err := p.coord.AcquireLease(
		ctx,
		item.TenantID,
		item.JobID,
		item.RunID,
		workerName,
		p.leaseTTLSeconds,
		p.maxTenantConcurrency,
		jobCap,
		run.FencingToken,
	)
	if err != nil {
		p.logger.Warn("lease acquisition failed", "run_id", item.RunID, "error", security.RedactString(err.Error()))
		return err
	}
	defer func() {
		relCtx, relCancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer relCancel()
		_, _ = p.coord.ReleaseLease(relCtx, lease)
	}()

	// Short Tx A (BEFORE outbound I/O): transition PENDING/RETRY_WAIT -> RUNNING with fencing token.
	// Transaction commits and DB connection is released BEFORE any outbound HTTP call starts.
	attempt := run.Attempt + 1
	runningRun, err := p.store.MarkRunRunning(ctx, scope, run.ID, lease.FencingToken, lease.OwnerToken, attempt, item.TraceID)
	if err != nil {
		return err
	}

	// Start lease heartbeat goroutine; if lease is lost, cancel execution context immediately.
	execCtx, execCancel := context.WithCancel(ctx)
	defer execCancel()

	heartbeatStop := make(chan struct{})
	var hbWg sync.WaitGroup
	hbWg.Add(1)
	go func() {
		defer hbWg.Done()
		interval := time.Duration(lease.TTLSeconds/3) * time.Second
		if interval < time.Second {
			interval = time.Second
		}
		ticker := time.NewTicker(interval)
		defer ticker.Stop()
		for {
			select {
			case <-heartbeatStop:
				return
			case <-execCtx.Done():
				return
			case <-ticker.C:
				ok, hbErr := p.coord.RenewLease(execCtx, lease)
				if hbErr != nil || !ok {
					p.logger.Warn("lease heartbeat lost; aborting execution", "run_id", run.ID, "fencing_token", lease.FencingToken)
					execCancel()
					return
				}
				if cancelled, cErr := p.coord.IsCancelSignalled(execCtx, run.ID); cErr == nil && cancelled {
					execCancel()
					return
				}
			}
		}
	}()

	// Outbound Execution Phase (NO DB transaction held!).
	execRes, execErr := p.exec.Execute(execCtx, job, runningRun)

	close(heartbeatStop)
	hbWg.Wait()

	// Short Tx B (AFTER outbound I/O): persist final/retry state guarded by fencing_token.
	persistCtx, persistCancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer persistCancel()

	if execErr == nil {
		summaryBytes, _ := json.Marshal(execRes)
		summaryBytes = security.RedactJSON(summaryBytes)
		if _, err := p.store.CompleteRunSuccess(persistCtx, scope, run.ID, lease.FencingToken, summaryBytes, item.TraceID); err != nil {
			return err
		}
		metrics.RunsTotal.WithLabelValues(model.RunStatusSucceeded).Inc()
		return nil
	}

	redactedErr := security.RedactString(execErr.Error())
	if attempt <= runningRun.MaxRetries {
		backoff := ComputeExponentialBackoff(job.RetryBackoffSeconds, attempt)
		nextRetry := time.Now().UTC().Add(backoff)
		if _, err := p.store.ScheduleRunRetry(persistCtx, scope, run.ID, lease.FencingToken, nextRetry, redactedErr, item.TraceID); err != nil {
			return err
		}
		metrics.RunsTotal.WithLabelValues(model.RunStatusRetryWait).Inc()

		// Schedule asynchronous re-enqueue after backoff when pool is running.
		go func(delay time.Duration, retryItem DispatchItem) {
			timer := time.NewTimer(delay)
			defer timer.Stop()
			select {
			case <-p.ctx.Done():
				return
			case <-timer.C:
				_ = p.Enqueue(retryItem)
			}
		}(backoff, item)
		return execErr
	}

	// Retries exhausted -> move to Dead Letter Queue (DLQ).
	actorID := item.ActorUserID
	if actorID == uuid.Nil {
		actorID = runningRun.CreatedBy
	}
	if _, _, err := p.store.MoveRunToDLQ(persistCtx, scope, run.ID, lease.FencingToken, redactedErr, actorID, item.TraceID); err != nil {
		return err
	}
	metrics.RunsTotal.WithLabelValues(model.RunStatusDeadLettered).Inc()
	metrics.DLQTotal.WithLabelValues("enqueued").Inc()
	return execErr
}

// ComputeExponentialBackoff calculates base * 2^(attempt-1) capped at 300 seconds.
func ComputeExponentialBackoff(baseSeconds int, attempt int) time.Duration {
	if baseSeconds <= 0 {
		baseSeconds = 5
	}
	if attempt < 1 {
		attempt = 1
	}
	shift := attempt - 1
	if shift > 6 {
		shift = 6
	}
	secs := baseSeconds * (1 << shift)
	if secs > 300 {
		secs = 300
	}
	return time.Duration(secs) * time.Second
}
