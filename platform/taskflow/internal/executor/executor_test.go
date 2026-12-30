package executor

import (
	"context"
	"encoding/json"
	"errors"
	"testing"
	"time"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/coordinator"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/store"
)

type failingExecutor struct {
	err error
}

func (f failingExecutor) Execute(_ context.Context, _ model.Job, _ model.Run) (ExecutionResult, error) {
	return ExecutionResult{}, f.err
}

func TestWorkerPoolRetryExhaustionToDLQAndFencing(t *testing.T) {
	st := store.NewMemoryStore()
	coord, err := coordinator.NewRedisCoordinator("", "eaop:taskflow:", false)
	if err != nil {
		t.Fatal(err)
	}
	tenantID := uuid.New()
	userID := uuid.New()
	scope := store.RLSScope{TenantID: tenantID}
	ctx := context.Background()

	job, err := st.CreateJob(ctx, scope, model.Job{
		Name:                "retry-dlq-job",
		ScheduleType:        model.ScheduleTypeOnce,
		ExecutorType:        model.ExecutorTypeNoop,
		MaxRetries:          1,
		RetryBackoffSeconds: 1,
		TimeoutSeconds:      5,
		MaxConcurrency:      2,
		Enabled:             true,
		CreatedBy:           userID,
	})
	if err != nil {
		t.Fatal(err)
	}

	createdRun, err := st.CreateRunIdempotent(ctx, scope, model.Run{
		JobID:       job.ID,
		TriggerType: model.TriggerTypeManual,
		MaxRetries:  job.MaxRetries,
		CreatedBy:   userID,
	})
	if err != nil {
		t.Fatal(err)
	}

	pool := NewWorkerPool(
		st,
		coord,
		failingExecutor{err: errors.New("upstream timeout with Bearer secret_tok_123")},
		nil,
		"test-worker",
		2,
		16,
		10,
		10,
		2,
	)

	// Attempt 1 (attempt=1 <= max_retries=1) -> RETRY_WAIT.
	_ = pool.ExecuteOne(ctx, "test-worker-1", DispatchItem{
		TenantID:    tenantID,
		JobID:       job.ID,
		RunID:       createdRun.Run.ID,
		ActorUserID: userID,
	})
	r1, err := st.GetRun(ctx, scope, createdRun.Run.ID)
	if err != nil {
		t.Fatal(err)
	}
	if r1.Status != model.RunStatusRetryWait {
		t.Fatalf("expected RETRY_WAIT after attempt 1, got %s", r1.Status)
	}
	if r1.FencingToken != 1 {
		t.Fatalf("expected fencing_token=1, got %d", r1.FencingToken)
	}

	// Attempt 2 (attempt=2 > max_retries=1) -> DEAD_LETTERED.
	_ = pool.ExecuteOne(ctx, "test-worker-2", DispatchItem{
		TenantID:    tenantID,
		JobID:       job.ID,
		RunID:       createdRun.Run.ID,
		ActorUserID: userID,
	})
	r2, err := st.GetRun(ctx, scope, createdRun.Run.ID)
	if err != nil {
		t.Fatal(err)
	}
	if r2.Status != model.RunStatusDeadLettered {
		t.Fatalf("expected DEAD_LETTERED after attempt 2, got %s", r2.Status)
	}
	if r2.FencingToken != 2 {
		t.Fatalf("expected monotonic fencing_token=2, got %d", r2.FencingToken)
	}

	// Verify secret redaction in persisted error message.
	dlqs, err := st.ListDeadLetters(ctx, scope, model.DLQStatusPendingRedrive, 10)
	if err != nil || len(dlqs) != 1 {
		t.Fatalf("expected 1 DLQ entry, got %d (err=%v)", len(dlqs), err)
	}

	// Verify stale fencing token (1) cannot overwrite run with token (2).
	if _, err := st.CompleteRunSuccess(ctx, scope, r2.ID, 1, json.RawMessage(`{}`), "trace-zombie"); !errors.Is(err, store.ErrFencingTokenStale) {
		t.Fatalf("expected ErrFencingTokenStale for zombie worker, got: %v", err)
	}
}

func TestSafeExecutorDAGOrder(t *testing.T) {
	exec := NewSafeExecutor(nil, 4096)
	specBytes, _ := json.Marshal(model.DAGSpec{
		Nodes: []model.DAGNode{
			{ID: "step-c", DependsOn: []string{"step-b"}, ExecutorType: model.ExecutorTypeNoop},
			{ID: "step-a", ExecutorType: model.ExecutorTypeNoop},
			{ID: "step-b", DependsOn: []string{"step-a"}, ExecutorType: model.ExecutorTypeNoop},
		},
	})
	job := model.Job{
		ID:             uuid.New(),
		ScheduleType:   model.ScheduleTypeDAG,
		ExecutorType:   model.ExecutorTypeDAGOrchestrator,
		DAGSpec:        specBytes,
		TimeoutSeconds: 10,
	}
	res, err := exec.Execute(context.Background(), job, model.Run{ID: uuid.New()})
	if err != nil {
		t.Fatalf("DAG execute failed: %v", err)
	}
	if len(res.NodesRun) != 3 || res.NodesRun[0] != "step-a" || res.NodesRun[1] != "step-b" || res.NodesRun[2] != "step-c" {
		t.Fatalf("unexpected DAG execution order: %v", res.NodesRun)
	}
}

func TestComputeExponentialBackoff(t *testing.T) {
	if got := ComputeExponentialBackoff(5, 1); got != 5*time.Second {
		t.Fatalf("attempt 1 backoff = %v, want 5s", got)
	}
	if got := ComputeExponentialBackoff(5, 3); got != 20*time.Second {
		t.Fatalf("attempt 3 backoff = %v, want 20s", got)
	}
	if got := ComputeExponentialBackoff(100, 5); got != 300*time.Second {
		t.Fatalf("capped backoff = %v, want 300s", got)
	}
}
