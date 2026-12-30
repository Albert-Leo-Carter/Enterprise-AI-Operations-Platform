package executor

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/metrics"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/scheduler"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/security"
)

// ExecutionResult holds redacted summary data from executing a job run.
type ExecutionResult struct {
	ExecutorType string         `json:"executor_type"`
	StatusCode   int            `json:"status_code,omitempty"`
	BodyPreview  string         `json:"body_preview,omitempty"`
	NodesRun     []string       `json:"nodes_run,omitempty"`
	DurationMs   int64          `json:"duration_ms"`
	Extra        map[string]any `json:"extra,omitempty"`
}

// Executor runs a job payload WITHOUT holding any database transaction.
type Executor interface {
	Execute(ctx context.Context, job model.Job, run model.Run) (ExecutionResult, error)
}

// SafeExecutor executes NOOP, HTTP_WEBHOOK, and DAG_ORCHESTRATOR jobs with SSRF & redaction protection.
type SafeExecutor struct {
	SSRFGuard        *security.SSRFGuard
	MaxResponseBytes int64
	// OverrideHTTPClient is optional and only used in unit tests against httptest.Server when explicitly injected.
	OverrideHTTPClient *http.Client
}

// NewSafeExecutor constructs a SafeExecutor with SSRF protection and bounded response reading.
func NewSafeExecutor(guard *security.SSRFGuard, maxResponseBytes int64) *SafeExecutor {
	if guard == nil {
		guard = security.NewSSRFGuard()
	}
	if maxResponseBytes <= 0 {
		maxResponseBytes = 65536
	}
	return &SafeExecutor{
		SSRFGuard:        guard,
		MaxResponseBytes: maxResponseBytes,
	}
}

// Execute dispatches to the appropriate job executor type.
func (e *SafeExecutor) Execute(ctx context.Context, job model.Job, run model.Run) (ExecutionResult, error) {
	start := time.Now()
	switch job.ExecutorType {
	case model.ExecutorTypeNoop:
		return ExecutionResult{
			ExecutorType: model.ExecutorTypeNoop,
			DurationMs:   time.Since(start).Milliseconds(),
			Extra:        map[string]any{"status": "noop_ok"},
		}, nil

	case model.ExecutorTypeHTTPWebhook:
		payload := run.Payload
		if len(payload) == 0 || string(payload) == "{}" {
			payload = job.Payload
		}
		var headers map[string]string
		if len(job.Headers) > 0 {
			_ = json.Unmarshal(job.Headers, &headers)
		}
		res, err := e.executeHTTP(ctx, job.TargetURL, job.HTTPMethod, headers, payload, time.Duration(job.TimeoutSeconds)*time.Second, run.TraceID)
		res.DurationMs = time.Since(start).Milliseconds()
		return res, err

	case model.ExecutorTypeDAGOrchestrator:
		return e.executeDAG(ctx, job, run, start)

	default:
		return ExecutionResult{}, fmt.Errorf("unsupported executor_type %q", job.ExecutorType)
	}
}

func (e *SafeExecutor) executeDAG(ctx context.Context, job model.Job, run model.Run, start time.Time) (ExecutionResult, error) {
	var spec model.DAGSpec
	if err := json.Unmarshal(job.DAGSpec, &spec); err != nil {
		return ExecutionResult{}, fmt.Errorf("invalid dag_spec JSON: %w", err)
	}
	ordered, err := scheduler.ValidateAndSortDAG(spec)
	if err != nil {
		return ExecutionResult{}, err
	}

	nodesRun := make([]string, 0, len(ordered))
	timeout := time.Duration(job.TimeoutSeconds) * time.Second
	for _, node := range ordered {
		if err := ctx.Err(); err != nil {
			return ExecutionResult{}, fmt.Errorf("DAG cancelled before node %q: %w", node.ID, err)
		}
		switch node.ExecutorType {
		case "", model.ExecutorTypeNoop:
			nodesRun = append(nodesRun, node.ID)
		case model.ExecutorTypeHTTPWebhook:
			method := node.HTTPMethod
			if method == "" {
				method = http.MethodPost
			}
			if _, err := e.executeHTTP(ctx, node.TargetURL, method, node.Headers, node.Payload, timeout, run.TraceID); err != nil {
				return ExecutionResult{}, fmt.Errorf("DAG node %q failed: %w", node.ID, err)
			}
			nodesRun = append(nodesRun, node.ID)
		default:
			return ExecutionResult{}, fmt.Errorf("DAG node %q has unsupported executor_type %q", node.ID, node.ExecutorType)
		}
	}

	return ExecutionResult{
		ExecutorType: model.ExecutorTypeDAGOrchestrator,
		NodesRun:     nodesRun,
		DurationMs:   time.Since(start).Milliseconds(),
	}, nil
}

func (e *SafeExecutor) executeHTTP(
	ctx context.Context,
	targetURL, method string,
	headers map[string]string,
	payload json.RawMessage,
	timeout time.Duration,
	traceID string,
) (ExecutionResult, error) {
	if method == "" {
		method = http.MethodPost
	}
	method = strings.ToUpper(strings.TrimSpace(method))
	if timeout <= 0 {
		timeout = 30 * time.Second
	}

	client := e.OverrideHTTPClient
	if client == nil {
		// Pre-validate URL & DNS resolution before creating request.
		if _, _, err := e.SSRFGuard.ValidateURL(ctx, targetURL); err != nil {
			metrics.SSRFBlockedTotal.Inc()
			return ExecutionResult{}, err
		}
		client = e.SSRFGuard.SafeHTTPClient(timeout)
	}

	reqCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	var bodyReader io.Reader
	if method != http.MethodGet && method != http.MethodHead && len(payload) > 0 {
		bodyReader = bytes.NewReader(payload)
	}

	req, err := http.NewRequestWithContext(reqCtx, method, targetURL, bodyReader)
	if err != nil {
		return ExecutionResult{}, fmt.Errorf("build outbound request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("User-Agent", "eaop-taskflow-api/1.0")
	if traceID != "" {
		req.Header.Set("X-Trace-Id", traceID)
	}
	for k, v := range headers {
		if strings.EqualFold(k, "Host") {
			continue
		}
		req.Header.Set(k, v)
	}

	resp, err := client.Do(req)
	if err != nil {
		if errors.Is(err, security.ErrSSRFBlocked) || errors.Is(err, security.ErrRedirectBlocked) {
			metrics.SSRFBlockedTotal.Inc()
		}
		return ExecutionResult{}, fmt.Errorf("outbound webhook failed: %s", security.RedactString(err.Error()))
	}
	defer resp.Body.Close()

	// Enforce response body size cap to prevent OOM DoS.
	limitedBody, readErr := io.ReadAll(io.LimitReader(resp.Body, e.MaxResponseBytes))
	if readErr != nil {
		return ExecutionResult{}, fmt.Errorf("read outbound response: %s", security.RedactString(readErr.Error()))
	}

	preview := security.RedactString(string(limitedBody))
	if len(preview) > 512 {
		preview = preview[:512] + "...[truncated]"
	}

	res := ExecutionResult{
		ExecutorType: model.ExecutorTypeHTTPWebhook,
		StatusCode:   resp.StatusCode,
		BodyPreview:  preview,
	}

	if resp.StatusCode >= 300 && resp.StatusCode < 400 {
		metrics.SSRFBlockedTotal.Inc()
		return res, fmt.Errorf("%w: received HTTP %d", security.ErrRedirectBlocked, resp.StatusCode)
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return res, fmt.Errorf("outbound webhook returned non-2xx HTTP %d: %s", resp.StatusCode, preview)
	}
	return res, nil
}
