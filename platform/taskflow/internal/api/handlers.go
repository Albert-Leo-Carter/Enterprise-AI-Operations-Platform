package api

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/auth"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/coordinator"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/executor"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/metrics"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/scheduler"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/security"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/store"
)

const maxRequestBodyBytes = 1 << 20 // 1 MiB

// Handler serves TaskFlow HTTP APIs and health probes.
type Handler struct {
	Store       store.Store
	Coordinator coordinator.Coordinator
	Pool        *executor.WorkerPool
	SSRFGuard   *security.SSRFGuard
}

func (h *Handler) HealthLive(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"status":  "alive",
		"service": "eaop-taskflow-api",
	})
}

func (h *Handler) HealthReady(w http.ResponseWriter, r *http.Request) {
	ctx := r.Context()
	checks := map[string]string{
		"postgres": "ok",
		"redis":    "ok",
	}
	ready := true

	if err := h.Store.Ping(ctx); err != nil {
		checks["postgres"] = "error"
		ready = false
	}
	if err := h.Coordinator.ProbeHealth(ctx); err != nil {
		checks["redis"] = "error"
		ready = false
	}

	statusCode := http.StatusOK
	statusLabel := "ready"
	if !ready {
		statusCode = http.StatusServiceUnavailable
		statusLabel = "not_ready"
	}
	writeJSON(w, statusCode, map[string]any{
		"status":  statusLabel,
		"service": "eaop-taskflow-api",
		"checks":  checks,
	})
}

type createJobRequest struct {
	Name                string          `json:"name"`
	Description         string          `json:"description"`
	ScheduleType        string          `json:"schedule_type"`
	CronExpr            string          `json:"cron_expr"`
	DAGSpec             json.RawMessage `json:"dag_spec"`
	ExecutorType        string          `json:"executor_type"`
	TargetURL           string          `json:"target_url"`
	HTTPMethod          string          `json:"http_method"`
	Headers             json.RawMessage `json:"headers"`
	Payload             json.RawMessage `json:"payload"`
	MaxRetries          *int            `json:"max_retries"`
	RetryBackoffSeconds *int            `json:"retry_backoff_seconds"`
	TimeoutSeconds      *int            `json:"timeout_seconds"`
	MaxConcurrency      *int            `json:"max_concurrency"`
	Enabled             *bool           `json:"enabled"`
	RunAt               *time.Time      `json:"run_at"`
}

func (h *Handler) CreateJob(w http.ResponseWriter, r *http.Request) {
	id, ok := auth.FromContext(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Missing identity context")
		return
	}

	var req createJobRequest
	if err := decodeJSONBody(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "INVALID_JSON", err.Error())
		return
	}

	req.Name = strings.TrimSpace(req.Name)
	if req.Name == "" || len(req.Name) > 128 {
		writeError(w, http.StatusBadRequest, "INVALID_JOB_NAME", "name is required (1..128 chars)")
		return
	}

	req.ScheduleType = strings.ToUpper(strings.TrimSpace(req.ScheduleType))
	req.ExecutorType = strings.ToUpper(strings.TrimSpace(req.ExecutorType))
	if req.ExecutorType == "" {
		if req.ScheduleType == model.ScheduleTypeDAG {
			req.ExecutorType = model.ExecutorTypeDAGOrchestrator
		} else {
			req.ExecutorType = model.ExecutorTypeHTTPWebhook
		}
	}

	var nextRunAt *time.Time
	switch req.ScheduleType {
	case model.ScheduleTypeCron:
		nr, err := scheduler.NextCronRun(req.CronExpr, time.Now().UTC())
		if err != nil {
			writeError(w, http.StatusBadRequest, "INVALID_CRON_EXPR", err.Error())
			return
		}
		nextRunAt = &nr
	case model.ScheduleTypeOnce:
		t := time.Now().UTC()
		if req.RunAt != nil {
			t = req.RunAt.UTC()
		}
		nextRunAt = &t
	case model.ScheduleTypeDAG:
		var spec model.DAGSpec
		if err := json.Unmarshal(req.DAGSpec, &spec); err != nil {
			writeError(w, http.StatusBadRequest, "INVALID_DAG_SPEC", "dag_spec must be valid JSON")
			return
		}
		nodes, err := scheduler.ValidateAndSortDAG(spec)
		if err != nil {
			writeError(w, http.StatusBadRequest, "INVALID_DAG_GRAPH", err.Error())
			return
		}
		for _, n := range nodes {
			if n.ExecutorType == model.ExecutorTypeHTTPWebhook {
				if _, _, err := h.SSRFGuard.ValidateURL(r.Context(), n.TargetURL); err != nil {
					metrics.SSRFBlockedTotal.Inc()
					writeError(w, http.StatusBadRequest, "SSRF_BLOCKED", err.Error())
					return
				}
			}
		}
	default:
		writeError(w, http.StatusBadRequest, "INVALID_SCHEDULE_TYPE", "schedule_type must be CRON, ONCE, or DAG")
		return
	}

	switch req.ExecutorType {
	case model.ExecutorTypeHTTPWebhook:
		if _, _, err := h.SSRFGuard.ValidateURL(r.Context(), req.TargetURL); err != nil {
			metrics.SSRFBlockedTotal.Inc()
			writeError(w, http.StatusBadRequest, "SSRF_BLOCKED", err.Error())
			return
		}
	case model.ExecutorTypeNoop, model.ExecutorTypeDAGOrchestrator:
		// valid
	default:
		writeError(w, http.StatusBadRequest, "INVALID_EXECUTOR_TYPE", "executor_type must be HTTP_WEBHOOK, NOOP, or DAG_ORCHESTRATOR")
		return
	}

	maxRetries := 3
	if req.MaxRetries != nil {
		maxRetries = *req.MaxRetries
	}
	if maxRetries < 0 || maxRetries > 10 {
		writeError(w, http.StatusBadRequest, "INVALID_MAX_RETRIES", "max_retries must be between 0 and 10")
		return
	}
	backoffSec := 5
	if req.RetryBackoffSeconds != nil {
		backoffSec = *req.RetryBackoffSeconds
	}
	if backoffSec < 1 || backoffSec > 3600 {
		writeError(w, http.StatusBadRequest, "INVALID_BACKOFF", "retry_backoff_seconds must be between 1 and 3600")
		return
	}
	timeoutSec := 30
	if req.TimeoutSeconds != nil {
		timeoutSec = *req.TimeoutSeconds
	}
	if timeoutSec < 1 || timeoutSec > 300 {
		writeError(w, http.StatusBadRequest, "INVALID_TIMEOUT", "timeout_seconds must be between 1 and 300")
		return
	}
	maxConc := 5
	if req.MaxConcurrency != nil {
		maxConc = *req.MaxConcurrency
	}
	if maxConc < 1 || maxConc > 100 {
		writeError(w, http.StatusBadRequest, "INVALID_CONCURRENCY", "max_concurrency must be between 1 and 100")
		return
	}
	enabled := true
	if req.Enabled != nil {
		enabled = *req.Enabled
	}

	job := model.Job{
		ID:                  uuid.New(),
		TenantID:            id.TenantID,
		Name:                req.Name,
		Description:         req.Description,
		ScheduleType:        req.ScheduleType,
		CronExpr:            strings.TrimSpace(req.CronExpr),
		DAGSpec:             req.DAGSpec,
		ExecutorType:        req.ExecutorType,
		TargetURL:           strings.TrimSpace(req.TargetURL),
		HTTPMethod:          strings.ToUpper(strings.TrimSpace(req.HTTPMethod)),
		Headers:             req.Headers,
		Payload:             req.Payload,
		MaxRetries:          maxRetries,
		RetryBackoffSeconds: backoffSec,
		TimeoutSeconds:      timeoutSec,
		MaxConcurrency:      maxConc,
		Enabled:             enabled,
		NextRunAt:           nextRunAt,
		CreatedBy:           id.UserID,
	}

	scope := store.RLSScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	created, err := h.Store.CreateJob(r.Context(), scope, job)
	if err != nil {
		handleStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"data": created})
}

func (h *Handler) ListJobs(w http.ResponseWriter, r *http.Request) {
	id, ok := auth.FromContext(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Missing identity context")
		return
	}
	limit := parseLimit(r.URL.Query().Get("limit"), 50)
	scope := store.RLSScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	jobs, err := h.Store.ListJobs(r.Context(), scope, limit)
	if err != nil {
		handleStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"data": jobs, "count": len(jobs)})
}

func (h *Handler) GetJob(w http.ResponseWriter, r *http.Request) {
	id, ok := auth.FromContext(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Missing identity context")
		return
	}
	jobID, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "INVALID_JOB_ID", "Invalid job UUID")
		return
	}
	scope := store.RLSScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	job, err := h.Store.GetJob(r.Context(), scope, jobID)
	if err != nil {
		handleStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"data": job})
}

type patchJobRequest struct {
	Enabled bool `json:"enabled"`
}

func (h *Handler) PatchJob(w http.ResponseWriter, r *http.Request) {
	id, ok := auth.FromContext(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Missing identity context")
		return
	}
	jobID, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "INVALID_JOB_ID", "Invalid job UUID")
		return
	}
	var req patchJobRequest
	if err := decodeJSONBody(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "INVALID_JSON", err.Error())
		return
	}
	scope := store.RLSScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	updated, err := h.Store.UpdateJobEnabled(r.Context(), scope, jobID, req.Enabled)
	if err != nil {
		handleStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"data": updated})
}

type createRunRequest struct {
	JobID        string          `json:"job_id"`
	TriggerType  string          `json:"trigger_type"`
	Payload      json.RawMessage `json:"payload"`
	ScheduledFor *time.Time      `json:"scheduled_for"`
}

func (h *Handler) CreateRun(w http.ResponseWriter, r *http.Request) {
	id, ok := auth.FromContext(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Missing identity context")
		return
	}

	// Fail-Closed check against Redis coordinator before accepting distributed dispatch.
	if err := h.Coordinator.ProbeHealth(r.Context()); err != nil {
		writeError(w, http.StatusServiceUnavailable, "REDIS_COORDINATOR_UNAVAILABLE", err.Error())
		return
	}

	var req createRunRequest
	if err := decodeJSONBody(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "INVALID_JSON", err.Error())
		return
	}

	jobID, err := uuid.Parse(strings.TrimSpace(req.JobID))
	if err != nil {
		writeError(w, http.StatusBadRequest, "INVALID_JOB_ID", "job_id must be a valid UUID")
		return
	}

	scope := store.RLSScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	job, err := h.Store.GetJob(r.Context(), scope, jobID)
	if err != nil {
		handleStoreError(w, err)
		return
	}
	if !job.Enabled {
		writeError(w, http.StatusConflict, "JOB_DISABLED", "Cannot dispatch run for disabled job")
		return
	}

	triggerType := strings.ToUpper(strings.TrimSpace(req.TriggerType))
	if triggerType == "" {
		triggerType = model.TriggerTypeManual
	}
	switch triggerType {
	case model.TriggerTypeManual, model.TriggerTypeCron, model.TriggerTypeOnce, model.TriggerTypeDAG:
	default:
		writeError(w, http.StatusBadRequest, "INVALID_TRIGGER_TYPE", "Invalid trigger_type")
		return
	}

	var idemKeyPtr *string
	if rawKey := strings.TrimSpace(r.Header.Get("Idempotency-Key")); rawKey != "" {
		if len(rawKey) > 128 {
			writeError(w, http.StatusBadRequest, "INVALID_IDEMPOTENCY_KEY", "Idempotency-Key max length is 128")
			return
		}
		idemKeyPtr = &rawKey
	}

	payload := req.Payload
	if len(payload) == 0 {
		payload = json.RawMessage(`{}`)
	}

	schedFor := time.Now().UTC()
	if req.ScheduledFor != nil {
		schedFor = req.ScheduledFor.UTC()
	}

	reqHash := computeCanonicalRequestHash(jobID, triggerType, payload)

	run := model.Run{
		ID:             uuid.New(),
		TenantID:       id.TenantID,
		JobID:          jobID,
		TriggerType:    triggerType,
		Status:         model.RunStatusPending,
		IdempotencyKey: idemKeyPtr,
		RequestHash:    reqHash,
		Payload:        payload,
		Attempt:        0,
		MaxRetries:     job.MaxRetries,
		FencingToken:   0,
		ScheduledFor:   schedFor,
		TraceID:        id.TraceID,
		CreatedBy:      id.UserID,
	}

	res, err := h.Store.CreateRunIdempotent(r.Context(), scope, run)
	if err != nil {
		handleStoreError(w, err)
		return
	}

	if res.Replayed {
		w.Header().Set("X-Idempotency-Replayed", "true")
		writeJSON(w, http.StatusOK, map[string]any{"data": res.Run, "idempotency_replayed": true})
		return
	}

	metrics.RunsTotal.WithLabelValues(model.RunStatusPending).Inc()

	if h.Pool != nil {
		if err := h.Pool.Enqueue(executor.DispatchItem{
			TenantID:    id.TenantID,
			JobID:       jobID,
			RunID:       res.Run.ID,
			ActorUserID: id.UserID,
			TraceID:     id.TraceID,
		}); err != nil {
			writeError(w, http.StatusServiceUnavailable, "WORKER_QUEUE_SATURATED", err.Error())
			return
		}
	}

	writeJSON(w, http.StatusAccepted, map[string]any{"data": res.Run, "idempotency_replayed": false})
}

func (h *Handler) ListRuns(w http.ResponseWriter, r *http.Request) {
	id, ok := auth.FromContext(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Missing identity context")
		return
	}
	var jobIDPtr *uuid.UUID
	if rawJobID := strings.TrimSpace(r.URL.Query().Get("job_id")); rawJobID != "" {
		parsed, err := uuid.Parse(rawJobID)
		if err != nil {
			writeError(w, http.StatusBadRequest, "INVALID_JOB_ID", "Invalid job_id filter")
			return
		}
		jobIDPtr = &parsed
	}
	status := strings.ToUpper(strings.TrimSpace(r.URL.Query().Get("status")))
	limit := parseLimit(r.URL.Query().Get("limit"), 50)

	scope := store.RLSScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	runs, err := h.Store.ListRuns(r.Context(), scope, jobIDPtr, status, limit)
	if err != nil {
		handleStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"data": runs, "count": len(runs)})
}

func (h *Handler) GetRun(w http.ResponseWriter, r *http.Request) {
	id, ok := auth.FromContext(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Missing identity context")
		return
	}
	runID, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "INVALID_RUN_ID", "Invalid run UUID")
		return
	}
	scope := store.RLSScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	run, err := h.Store.GetRun(r.Context(), scope, runID)
	if err != nil {
		handleStoreError(w, err)
		return
	}
	logs, err := h.Store.ListExecutionLogs(r.Context(), scope, runID, 100)
	if err != nil {
		handleStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"data":           run,
		"execution_logs": logs,
	})
}

func (h *Handler) CancelRun(w http.ResponseWriter, r *http.Request) {
	id, ok := auth.FromContext(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Missing identity context")
		return
	}
	runID, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "INVALID_RUN_ID", "Invalid run UUID")
		return
	}
	if err := h.Coordinator.SignalCancel(r.Context(), runID, time.Hour); err != nil {
		if errors.Is(err, coordinator.ErrCoordinatorUnavailable) {
			writeError(w, http.StatusServiceUnavailable, "REDIS_COORDINATOR_UNAVAILABLE", err.Error())
			return
		}
	}
	scope := store.RLSScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	run, err := h.Store.CancelRun(r.Context(), scope, runID, id.TraceID)
	if err != nil {
		handleStoreError(w, err)
		return
	}
	metrics.RunsTotal.WithLabelValues(model.RunStatusCancelled).Inc()
	writeJSON(w, http.StatusOK, map[string]any{"data": run})
}

func (h *Handler) ListDLQ(w http.ResponseWriter, r *http.Request) {
	id, ok := auth.FromContext(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Missing identity context")
		return
	}
	status := strings.ToUpper(strings.TrimSpace(r.URL.Query().Get("status")))
	limit := parseLimit(r.URL.Query().Get("limit"), 50)
	scope := store.RLSScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	items, err := h.Store.ListDeadLetters(r.Context(), scope, status, limit)
	if err != nil {
		handleStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"data": items, "count": len(items)})
}

type redriveRequest struct {
	Reason string `json:"reason"`
}

func (h *Handler) RedriveDLQ(w http.ResponseWriter, r *http.Request) {
	id, ok := auth.FromContext(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Missing identity context")
		return
	}
	if err := h.Coordinator.ProbeHealth(r.Context()); err != nil {
		writeError(w, http.StatusServiceUnavailable, "REDIS_COORDINATOR_UNAVAILABLE", err.Error())
		return
	}
	dlqID, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "INVALID_DLQ_ID", "Invalid DLQ UUID")
		return
	}
	var req redriveRequest
	if r.Body != nil {
		_ = decodeJSONBody(r, &req)
	}
	reason := strings.TrimSpace(req.Reason)
	if reason == "" {
		reason = "Manual operator redrive"
	}

	scope := store.RLSScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	dlq, newRun, err := h.Store.RedriveDeadLetter(r.Context(), scope, dlqID, id.UserID, reason, id.TraceID)
	if err != nil {
		handleStoreError(w, err)
		return
	}
	metrics.DLQTotal.WithLabelValues("redriven").Inc()

	if h.Pool != nil {
		_ = h.Pool.Enqueue(executor.DispatchItem{
			TenantID:    id.TenantID,
			JobID:       newRun.JobID,
			RunID:       newRun.ID,
			ActorUserID: id.UserID,
			TraceID:     id.TraceID,
		})
	}

	writeJSON(w, http.StatusAccepted, map[string]any{
		"dead_letter": dlq,
		"run":         newRun,
	})
}

func computeCanonicalRequestHash(jobID uuid.UUID, triggerType string, payload json.RawMessage) string {
	var normalized any
	if err := json.Unmarshal(payload, &normalized); err != nil {
		normalized = string(payload)
	}
	canonicalBytes, _ := json.Marshal(map[string]any{
		"job_id":       jobID.String(),
		"trigger_type": triggerType,
		"payload":      normalized,
	})
	sum := sha256.Sum256(canonicalBytes)
	return hex.EncodeToString(sum[:])
}

func decodeJSONBody(r *http.Request, dst any) error {
	defer r.Body.Close()
	body, err := io.ReadAll(io.LimitReader(r.Body, maxRequestBodyBytes))
	if err != nil {
		return err
	}
	if len(strings.TrimSpace(string(body))) == 0 {
		return nil
	}
	return json.Unmarshal(body, dst)
}

func parseLimit(raw string, def int) int {
	if raw == "" {
		return def
	}
	n, err := strconv.Atoi(raw)
	if err != nil || n <= 0 {
		return def
	}
	if n > 200 {
		return 200
	}
	return n
}

func handleStoreError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, store.ErrNotFound):
		writeError(w, http.StatusNotFound, "NOT_FOUND", err.Error())
	case errors.Is(err, store.ErrIdempotencyConflict):
		writeError(w, http.StatusConflict, "IDEMPOTENCY_PAYLOAD_CONFLICT", err.Error())
	case errors.Is(err, store.ErrDLQAlreadyRedriven):
		writeError(w, http.StatusConflict, "DLQ_ALREADY_REDRIVEN", err.Error())
	case errors.Is(err, store.ErrConflict), errors.Is(err, store.ErrFencingTokenStale):
		writeError(w, http.StatusConflict, "CONFLICT", err.Error())
	case errors.Is(err, store.ErrHQReadOnly):
		writeError(w, http.StatusForbidden, "HQ_SUPERVISORY_READ_ONLY", err.Error())
	case errors.Is(err, coordinator.ErrCoordinatorUnavailable):
		writeError(w, http.StatusServiceUnavailable, "REDIS_COORDINATOR_UNAVAILABLE", err.Error())
	default:
		writeError(w, http.StatusInternalServerError, "INTERNAL_ERROR", security.RedactString(err.Error()))
	}
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func writeError(w http.ResponseWriter, status int, code, message string) {
	writeJSON(w, status, map[string]any{
		"error": map[string]any{
			"code":    code,
			"message": message,
		},
	})
}
