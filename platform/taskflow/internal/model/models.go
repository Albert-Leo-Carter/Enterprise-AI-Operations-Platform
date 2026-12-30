package model

import (
	"encoding/json"
	"time"

	"github.com/google/uuid"
)

const (
	ScheduleTypeCron = "CRON"
	ScheduleTypeOnce = "ONCE"
	ScheduleTypeDAG  = "DAG"

	ExecutorTypeHTTPWebhook     = "HTTP_WEBHOOK"
	ExecutorTypeNoop            = "NOOP"
	ExecutorTypeDAGOrchestrator = "DAG_ORCHESTRATOR"

	TriggerTypeManual     = "MANUAL"
	TriggerTypeCron       = "CRON"
	TriggerTypeOnce       = "ONCE"
	TriggerTypeDAG        = "DAG"
	TriggerTypeDLQRedrive = "DLQ_REDRIVE"

	RunStatusPending      = "PENDING"
	RunStatusRunning      = "RUNNING"
	RunStatusSucceeded    = "SUCCEEDED"
	RunStatusRetryWait    = "RETRY_WAIT"
	RunStatusFailed       = "FAILED"
	RunStatusDeadLettered = "DEAD_LETTERED"
	RunStatusCancelled    = "CANCELLED"

	DLQStatusPendingRedrive = "PENDING_REDRIVE"
	DLQStatusRedriven       = "REDRIVEN"
	DLQStatusDiscarded      = "DISCARDED"
)

// DAGNode defines a single node in a DAG job specification.
type DAGNode struct {
	ID           string            `json:"id"`
	DependsOn    []string          `json:"depends_on,omitempty"`
	ExecutorType string            `json:"executor_type"`
	TargetURL    string            `json:"target_url,omitempty"`
	HTTPMethod   string            `json:"http_method,omitempty"`
	Headers      map[string]string `json:"headers,omitempty"`
	Payload      json.RawMessage   `json:"payload,omitempty"`
}

// DAGSpec defines a directed acyclic graph of task nodes.
type DAGSpec struct {
	Nodes []DAGNode `json:"nodes"`
}

// Job represents a scheduled, one-shot, or DAG job definition.
type Job struct {
	ID                  uuid.UUID       `json:"id"`
	TenantID            uuid.UUID       `json:"tenant_id"`
	Name                string          `json:"name"`
	Description         string          `json:"description"`
	ScheduleType        string          `json:"schedule_type"`
	CronExpr            string          `json:"cron_expr,omitempty"`
	DAGSpec             json.RawMessage `json:"dag_spec,omitempty"`
	ExecutorType        string          `json:"executor_type"`
	TargetURL           string          `json:"target_url,omitempty"`
	HTTPMethod          string          `json:"http_method"`
	Headers             json.RawMessage `json:"headers,omitempty"`
	Payload             json.RawMessage `json:"payload,omitempty"`
	MaxRetries          int             `json:"max_retries"`
	RetryBackoffSeconds int             `json:"retry_backoff_seconds"`
	TimeoutSeconds      int             `json:"timeout_seconds"`
	MaxConcurrency      int             `json:"max_concurrency"`
	Enabled             bool            `json:"enabled"`
	NextRunAt           *time.Time      `json:"next_run_at,omitempty"`
	CreatedBy           uuid.UUID       `json:"created_by"`
	CreatedAt           time.Time       `json:"created_at"`
	UpdatedAt           time.Time       `json:"updated_at"`
}

// Run represents a single execution instance of a Job.
type Run struct {
	ID                uuid.UUID       `json:"id"`
	TenantID          uuid.UUID       `json:"tenant_id"`
	JobID             uuid.UUID       `json:"job_id"`
	TriggerType       string          `json:"trigger_type"`
	Status            string          `json:"status"`
	IdempotencyKey    *string         `json:"idempotency_key,omitempty"`
	RequestHash       string          `json:"request_hash,omitempty"`
	Payload           json.RawMessage `json:"payload,omitempty"`
	Attempt           int             `json:"attempt"`
	MaxRetries        int             `json:"max_retries"`
	FencingToken      int64           `json:"fencing_token"`
	LeaseOwner        string          `json:"lease_owner,omitempty"`
	ScheduledFor      time.Time       `json:"scheduled_for"`
	StartedAt         *time.Time      `json:"started_at,omitempty"`
	FinishedAt        *time.Time      `json:"finished_at,omitempty"`
	NextRetryAt       *time.Time      `json:"next_retry_at,omitempty"`
	LastError         string          `json:"last_error,omitempty"`
	ResultSummary     json.RawMessage `json:"result_summary,omitempty"`
	RedrivenFromDLQID *uuid.UUID      `json:"redriven_from_dlq_id,omitempty"`
	TraceID           string          `json:"trace_id,omitempty"`
	CreatedBy         uuid.UUID       `json:"created_by"`
	CreatedAt         time.Time       `json:"created_at"`
	UpdatedAt         time.Time       `json:"updated_at"`
}

// DeadLetter represents a run that exhausted all retries.
type DeadLetter struct {
	ID            uuid.UUID       `json:"id"`
	TenantID      uuid.UUID       `json:"tenant_id"`
	JobID         uuid.UUID       `json:"job_id"`
	RunID         uuid.UUID       `json:"run_id"`
	Payload       json.RawMessage `json:"payload,omitempty"`
	ErrorMessage  string          `json:"error_message"`
	Attempts      int             `json:"attempts"`
	Status        string          `json:"status"`
	RedrivenRunID *uuid.UUID      `json:"redriven_run_id,omitempty"`
	RedrivenBy    *uuid.UUID      `json:"redriven_by,omitempty"`
	RedrivenAt    *time.Time      `json:"redriven_at,omitempty"`
	CreatedAt     time.Time       `json:"created_at"`
	UpdatedAt     time.Time       `json:"updated_at"`
}

// ExecutionLog is an immutable append-only audit event for run execution.
type ExecutionLog struct {
	ID           uuid.UUID       `json:"id"`
	TenantID     uuid.UUID       `json:"tenant_id"`
	JobID        uuid.UUID       `json:"job_id"`
	RunID        uuid.UUID       `json:"run_id"`
	Attempt      int             `json:"attempt"`
	FencingToken int64           `json:"fencing_token"`
	EventType    string          `json:"event_type"`
	Message      string          `json:"message"`
	Metadata     json.RawMessage `json:"metadata,omitempty"`
	TraceID      string          `json:"trace_id,omitempty"`
	CreatedAt    time.Time       `json:"created_at"`
}

// DLQAuditLog is an immutable append-only audit event for DLQ operations.
type DLQAuditLog struct {
	ID          uuid.UUID  `json:"id"`
	TenantID    uuid.UUID  `json:"tenant_id"`
	DLQID       uuid.UUID  `json:"dlq_id"`
	RunID       uuid.UUID  `json:"run_id"`
	Action      string     `json:"action"`
	ActorUserID uuid.UUID  `json:"actor_user_id"`
	TargetRunID *uuid.UUID `json:"target_run_id,omitempty"`
	Reason      string     `json:"reason"`
	TraceID     string     `json:"trace_id,omitempty"`
	CreatedAt   time.Time  `json:"created_at"`
}
