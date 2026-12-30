package api

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/auth"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/config"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/connector"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/engine"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/lock"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/metrics"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/security"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/store"
)

const maxControlPlaneBodyBytes = 1 << 20 // 1 MiB for control-plane JSON requests

// Server wires HTTP routes for eaop-datasync-api.
type Server struct {
	cfg      config.Config
	store    store.Store
	locker   lock.Locker
	verifier *auth.JWKSVerifier
	registry *connector.Registry
	cipher   *security.CredentialCipher
	metrics  *metrics.Registry
	logger   *slog.Logger
	mux      *http.ServeMux
}

// NewServer constructs the HTTP handler with all EAOP DataSync routes and security middlewares.
func NewServer(
	cfg config.Config,
	st store.Store,
	lk lock.Locker,
	verifier *auth.JWKSVerifier,
	registry *connector.Registry,
	cipher *security.CredentialCipher,
	reg *metrics.Registry,
	logger *slog.Logger,
) *Server {
	if logger == nil {
		logger = slog.Default()
	}
	if reg == nil {
		reg = metrics.NewRegistry()
	}
	s := &Server{
		cfg:      cfg,
		store:    st,
		locker:   lk,
		verifier: verifier,
		registry: registry,
		cipher:   cipher,
		metrics:  reg,
		logger:   logger,
		mux:      http.NewServeMux(),
	}
	s.registerRoutes()
	return s
}

func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	s.metrics.HTTPRequestsTotal.Add(1)
	s.mux.ServeHTTP(w, r)
}

func (s *Server) registerRoutes() {
	// Operational probes & Prometheus metrics
	s.mux.HandleFunc("GET /health/live", s.handleHealthLive)
	s.mux.HandleFunc("GET /health/ready", s.handleHealthReady)
	s.mux.HandleFunc("GET /metrics", s.metrics.Handler)

	// Connector Hub (/api/v1/datasync/connectors)
	s.mux.Handle("POST /api/v1/datasync/connectors", s.requireAuth(http.HandlerFunc(s.handleCreateConnector)))
	s.mux.Handle("GET /api/v1/datasync/connectors", s.requireAuth(http.HandlerFunc(s.handleListConnectors)))
	s.mux.Handle("GET /api/v1/datasync/connectors/{id}", s.requireAuth(http.HandlerFunc(s.handleGetConnector)))
	s.mux.Handle("DELETE /api/v1/datasync/connectors/{id}", s.requireAuth(http.HandlerFunc(s.handleDeleteConnector)))
	s.mux.Handle("POST /api/v1/datasync/connectors/{id}/test", s.requireAuth(http.HandlerFunc(s.handleTestConnector)))

	// DataSync Pipelines (/api/v1/datasync/pipelines)
	s.mux.Handle("POST /api/v1/datasync/pipelines", s.requireAuth(http.HandlerFunc(s.handleCreatePipeline)))
	s.mux.Handle("GET /api/v1/datasync/pipelines", s.requireAuth(http.HandlerFunc(s.handleListPipelines)))
	s.mux.Handle("GET /api/v1/datasync/pipelines/{id}", s.requireAuth(http.HandlerFunc(s.handleGetPipeline)))

	// Sync Runs (/api/v1/datasync/pipelines/{id}/runs & /api/v1/datasync/sync-runs)
	s.mux.Handle("POST /api/v1/datasync/pipelines/{id}/runs", s.requireAuth(http.HandlerFunc(s.handleTriggerPipelineRun)))
	s.mux.Handle("POST /api/v1/datasync/sync-runs", s.requireAuth(http.HandlerFunc(s.handleTriggerSyncRun)))
	s.mux.Handle("GET /api/v1/datasync/sync-runs", s.requireAuth(http.HandlerFunc(s.handleListSyncRuns)))
	s.mux.Handle("GET /api/v1/datasync/sync-runs/{id}", s.requireAuth(http.HandlerFunc(s.handleGetSyncRun)))

	// Audit Events (/api/v1/datasync/audit-events)
	s.mux.Handle("GET /api/v1/datasync/audit-events", s.requireAuth(http.HandlerFunc(s.handleListAuditEvents)))
}

func (s *Server) requireAuth(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		id, status, err := s.verifier.ValidateRequestAuth(r)
		if err != nil {
			code := "DATASYNC_UNAUTHORIZED"
			if errors.Is(err, auth.ErrTenantSpoofing) {
				code = "DATASYNC_TENANT_SPOOFING_BLOCKED"
			} else if errors.Is(err, auth.ErrHQReadOnlyBlocked) {
				code = "DATASYNC_HQ_SUPERVISORY_READ_ONLY"
			}
			writeError(w, status, code, err.Error())
			return
		}
		ctx := auth.WithIdentity(r.Context(), id)
		next.ServeHTTP(w, r.WithContext(ctx))
	})
}

func (s *Server) handleHealthLive(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"status":  "alive",
		"service": s.cfg.ServiceName,
	})
}

func (s *Server) handleHealthReady(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
	defer cancel()

	pgOK := true
	redisOK := true
	details := map[string]string{
		"postgres": "ok",
		"redis":    "ok",
	}

	if err := s.store.Ping(ctx); err != nil {
		pgOK = false
		details["postgres"] = security.RedactString(err.Error())
	}
	if err := s.locker.Ping(ctx); err != nil {
		redisOK = false
		details["redis"] = security.RedactString(err.Error())
	}

	if !pgOK || !redisOK {
		writeJSON(w, http.StatusServiceUnavailable, map[string]any{
			"status":  "not_ready",
			"service": s.cfg.ServiceName,
			"checks":  details,
		})
		return
	}

	writeJSON(w, http.StatusOK, map[string]any{
		"status":  "ready",
		"service": s.cfg.ServiceName,
		"checks":  details,
	})
}

type createConnectorRequest struct {
	Name                     string                  `json:"name"`
	Protocol                 model.ConnectorProtocol `json:"protocol"`
	Endpoint                 string                  `json:"endpoint"`
	HostKeyFingerprintSHA256 string                  `json:"host_key_fingerprint_sha256"`
	Credentials              json.RawMessage         `json:"credentials"`
	Config                   map[string]any          `json:"config"`
	Enabled                  *bool                   `json:"enabled"`
}

func (s *Server) handleCreateConnector(w http.ResponseWriter, r *http.Request) {
	id, _ := auth.FromContext(r.Context())
	var req createConnectorRequest
	if err := decodeJSONBody(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "DATASYNC_INVALID_JSON", err.Error())
		return
	}

	enabled := true
	if req.Enabled != nil {
		enabled = *req.Enabled
	}
	if req.Config == nil {
		req.Config = map[string]any{}
	}

	conn := model.Connector{
		Name:                     strings.TrimSpace(req.Name),
		Protocol:                 req.Protocol,
		Endpoint:                 strings.TrimSpace(req.Endpoint),
		HostKeyFingerprintSHA256: strings.TrimSpace(req.HostKeyFingerprintSHA256),
		Config:                   req.Config,
		Enabled:                  enabled,
		CreatedBy:                id.UserID,
	}

	if err := s.registry.ValidateConnector(r.Context(), conn, s.cfg.IsDev()); err != nil {
		if errors.Is(err, security.ErrSSRFBlocked) {
			s.metrics.SSRFBlockedTotal.Add(1)
			writeError(w, http.StatusUnprocessableEntity, "DATASYNC_SSRF_BLOCKED", security.RedactString(err.Error()))
			return
		}
		if errors.Is(err, connector.ErrHostKeyPinRequired) {
			writeError(w, http.StatusUnprocessableEntity, "DATASYNC_SFTP_HOST_KEY_PIN_REQUIRED", err.Error())
			return
		}
		writeError(w, http.StatusUnprocessableEntity, "DATASYNC_INVALID_CONNECTOR", security.RedactString(err.Error()))
		return
	}

	if len(req.Credentials) > 0 && string(req.Credentials) != "null" {
		enc, err := s.cipher.Encrypt(string(req.Credentials))
		if err != nil {
			writeError(w, http.StatusInternalServerError, "DATASYNC_CREDENTIAL_ENCRYPT_ERROR", "failed to encrypt credentials")
			return
		}
		conn.EncryptedCredentials = enc
	}

	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	created, err := s.store.CreateConnector(r.Context(), scope, conn)
	if err != nil {
		if errors.Is(err, store.ErrConflict) {
			writeError(w, http.StatusConflict, "DATASYNC_CONNECTOR_EXISTS", "connector name already exists for tenant")
			return
		}
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}

	_ = s.store.InsertAuditEvent(r.Context(), scope, model.AuditEvent{
		EventType:    "CONNECTOR_CREATED",
		ResourceType: "connector",
		ResourceID:   created.ID.String(),
		ActorUserID:  id.UserID,
		TraceID:      traceIDFromRequest(r),
		Metadata: security.RedactMap(map[string]any{
			"name":     created.Name,
			"protocol": string(created.Protocol),
			"endpoint": security.RedactString(created.Endpoint),
		}),
	})

	writeJSON(w, http.StatusCreated, created)
}

func (s *Server) handleListConnectors(w http.ResponseWriter, r *http.Request) {
	id, _ := auth.FromContext(r.Context())
	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	items, err := s.store.ListConnectors(r.Context(), scope)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": items, "count": len(items)})
}

func (s *Server) handleGetConnector(w http.ResponseWriter, r *http.Request) {
	id, _ := auth.FromContext(r.Context())
	connID, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "DATASYNC_INVALID_ID", "invalid connector UUID")
		return
	}
	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	item, err := s.store.GetConnector(r.Context(), scope, connID)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeError(w, http.StatusNotFound, "DATASYNC_NOT_FOUND", "connector not found")
			return
		}
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}
	writeJSON(w, http.StatusOK, item)
}

func (s *Server) handleDeleteConnector(w http.ResponseWriter, r *http.Request) {
	id, _ := auth.FromContext(r.Context())
	connID, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "DATASYNC_INVALID_ID", "invalid connector UUID")
		return
	}
	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	if err := s.store.DeleteConnector(r.Context(), scope, connID); err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeError(w, http.StatusNotFound, "DATASYNC_NOT_FOUND", "connector not found")
			return
		}
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}
	_ = s.store.InsertAuditEvent(r.Context(), scope, model.AuditEvent{
		EventType:    "CONNECTOR_DELETED",
		ResourceType: "connector",
		ResourceID:   connID.String(),
		ActorUserID:  id.UserID,
		TraceID:      traceIDFromRequest(r),
	})
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) handleTestConnector(w http.ResponseWriter, r *http.Request) {
	id, _ := auth.FromContext(r.Context())
	connID, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "DATASYNC_INVALID_ID", "invalid connector UUID")
		return
	}
	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}

	// Short transaction: load connector & immediately release DB connection BEFORE outbound network call.
	conn, err := s.store.GetConnector(r.Context(), scope, connID)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeError(w, http.StatusNotFound, "DATASYNC_NOT_FOUND", "connector not found")
			return
		}
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}

	decrypted, err := s.cipher.Decrypt(conn.EncryptedCredentials)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "DATASYNC_CREDENTIAL_DECRYPT_ERROR", "failed to decrypt credentials")
		return
	}

	adapter, err := s.registry.Get(conn.Protocol)
	if err != nil {
		writeError(w, http.StatusUnprocessableEntity, "DATASYNC_UNSUPPORTED_PROTOCOL", err.Error())
		return
	}

	// Outbound call executes with ZERO open DB transaction.
	if err := adapter.TestConnection(r.Context(), connector.FetchRequest{
		Connector:            conn,
		DecryptedCredentials: decrypted,
		Timeout:              10 * time.Second,
		TraceID:              traceIDFromRequest(r),
	}); err != nil {
		if errors.Is(err, security.ErrSSRFBlocked) {
			s.metrics.SSRFBlockedTotal.Add(1)
			writeError(w, http.StatusUnprocessableEntity, "DATASYNC_SSRF_BLOCKED", security.RedactString(err.Error()))
			return
		}
		if errors.Is(err, connector.ErrHostKeyPinRequired) {
			writeError(w, http.StatusUnprocessableEntity, "DATASYNC_SFTP_HOST_KEY_PIN_REQUIRED", err.Error())
			return
		}
		writeError(w, http.StatusBadGateway, "DATASYNC_CONNECTOR_UNREACHABLE", security.RedactString(err.Error()))
		return
	}

	writeJSON(w, http.StatusOK, map[string]any{
		"connector_id": conn.ID,
		"protocol":     conn.Protocol,
		"status":       "ok",
	})
}

type createPipelineRequest struct {
	Name              string     `json:"name"`
	SourceConnectorID uuid.UUID  `json:"source_connector_id"`
	TargetConnectorID *uuid.UUID `json:"target_connector_id"`
	MaxConcurrency    int        `json:"max_concurrency"`
	ChannelBufferSize int        `json:"channel_buffer_size"`
	BatchSize         int        `json:"batch_size"`
	MaxPayloadBytes   int64      `json:"max_payload_bytes"`
	TimeoutSeconds    int        `json:"timeout_seconds"`
	CheckpointField   string     `json:"checkpoint_field"`
	CheckpointCursor  string     `json:"checkpoint_cursor"`
	DecimalFields     []string   `json:"decimal_fields"`
	Enabled           *bool      `json:"enabled"`
}

func (s *Server) handleCreatePipeline(w http.ResponseWriter, r *http.Request) {
	id, _ := auth.FromContext(r.Context())
	var req createPipelineRequest
	if err := decodeJSONBody(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "DATASYNC_INVALID_JSON", err.Error())
		return
	}
	if strings.TrimSpace(req.Name) == "" || req.SourceConnectorID == uuid.Nil {
		writeError(w, http.StatusUnprocessableEntity, "DATASYNC_INVALID_PIPELINE", "name and source_connector_id are required")
		return
	}

	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	if _, err := s.store.GetConnector(r.Context(), scope, req.SourceConnectorID); err != nil {
		writeError(w, http.StatusUnprocessableEntity, "DATASYNC_SOURCE_CONNECTOR_NOT_FOUND", "source connector not found in tenant scope")
		return
	}

	if req.MaxConcurrency <= 0 {
		req.MaxConcurrency = 4
	}
	if req.MaxConcurrency > 64 {
		req.MaxConcurrency = 64
	}
	if req.ChannelBufferSize <= 0 {
		req.ChannelBufferSize = 16
	}
	if req.BatchSize <= 0 {
		req.BatchSize = 100
	}
	if req.MaxPayloadBytes <= 0 {
		req.MaxPayloadBytes = s.cfg.DefaultMaxPayloadBytes
	}
	if req.MaxPayloadBytes < 1024 {
		req.MaxPayloadBytes = 1024
	}
	if req.TimeoutSeconds <= 0 {
		req.TimeoutSeconds = int(s.cfg.DefaultTimeout.Seconds())
	}
	if strings.TrimSpace(req.CheckpointField) == "" {
		req.CheckpointField = "cursor"
	}
	enabled := true
	if req.Enabled != nil {
		enabled = *req.Enabled
	}

	p := model.Pipeline{
		Name:              strings.TrimSpace(req.Name),
		SourceConnectorID: req.SourceConnectorID,
		TargetConnectorID: req.TargetConnectorID,
		MaxConcurrency:    req.MaxConcurrency,
		ChannelBufferSize: req.ChannelBufferSize,
		BatchSize:         req.BatchSize,
		MaxPayloadBytes:   req.MaxPayloadBytes,
		TimeoutSeconds:    req.TimeoutSeconds,
		CheckpointField:   strings.TrimSpace(req.CheckpointField),
		CheckpointCursor:  strings.TrimSpace(req.CheckpointCursor),
		DecimalFields:     req.DecimalFields,
		Enabled:           enabled,
		CreatedBy:         id.UserID,
	}

	created, err := s.store.CreatePipeline(r.Context(), scope, p)
	if err != nil {
		if errors.Is(err, store.ErrConflict) {
			writeError(w, http.StatusConflict, "DATASYNC_PIPELINE_EXISTS", "pipeline name already exists for tenant")
			return
		}
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}

	_ = s.store.InsertAuditEvent(r.Context(), scope, model.AuditEvent{
		EventType:    "PIPELINE_CREATED",
		ResourceType: "pipeline",
		ResourceID:   created.ID.String(),
		ActorUserID:  id.UserID,
		TraceID:      traceIDFromRequest(r),
		Metadata: map[string]any{
			"name":               created.Name,
			"max_concurrency":    created.MaxConcurrency,
			"max_payload_bytes":  created.MaxPayloadBytes,
			"checkpoint_field":   created.CheckpointField,
		},
	})

	writeJSON(w, http.StatusCreated, created)
}

func (s *Server) handleListPipelines(w http.ResponseWriter, r *http.Request) {
	id, _ := auth.FromContext(r.Context())
	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	items, err := s.store.ListPipelines(r.Context(), scope)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": items, "count": len(items)})
}

func (s *Server) handleGetPipeline(w http.ResponseWriter, r *http.Request) {
	id, _ := auth.FromContext(r.Context())
	pipeID, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "DATASYNC_INVALID_ID", "invalid pipeline UUID")
		return
	}
	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	item, err := s.store.GetPipeline(r.Context(), scope, pipeID)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeError(w, http.StatusNotFound, "DATASYNC_NOT_FOUND", "pipeline not found")
			return
		}
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}
	writeJSON(w, http.StatusOK, item)
}

type triggerSyncRunRequest struct {
	PipelineID              uuid.UUID `json:"pipeline_id"`
	IdempotencyKey          string    `json:"idempotency_key"`
	ResumeFromCheckpoint    string    `json:"resume_from_checkpoint"`
	MaxPayloadBytesOverride int64     `json:"max_payload_bytes_override"`
}

func (s *Server) handleTriggerPipelineRun(w http.ResponseWriter, r *http.Request) {
	pipeID, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "DATASYNC_INVALID_ID", "invalid pipeline UUID")
		return
	}
	s.executeTriggerSyncRun(w, r, pipeID)
}

func (s *Server) handleTriggerSyncRun(w http.ResponseWriter, r *http.Request) {
	s.executeTriggerSyncRun(w, r, uuid.Nil)
}

func (s *Server) executeTriggerSyncRun(w http.ResponseWriter, r *http.Request, pathPipeID uuid.UUID) {
	id, _ := auth.FromContext(r.Context())
	var req triggerSyncRunRequest
	if r.Body != nil && r.ContentLength != 0 {
		if err := decodeJSONBody(r, &req); err != nil && !errors.Is(err, io.EOF) {
			writeError(w, http.StatusBadRequest, "DATASYNC_INVALID_JSON", err.Error())
			return
		}
	}
	if pathPipeID != uuid.Nil {
		req.PipelineID = pathPipeID
	}
	if req.PipelineID == uuid.Nil {
		writeError(w, http.StatusBadRequest, "DATASYNC_MISSING_PIPELINE_ID", "pipeline_id is required")
		return
	}

	idemKey := strings.TrimSpace(r.Header.Get("Idempotency-Key"))
	if idemKey == "" {
		idemKey = strings.TrimSpace(req.IdempotencyKey)
	}
	if idemKey == "" {
		writeError(w, http.StatusBadRequest, "DATASYNC_IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required")
		return
	}

	payloadHash := computeSyncPayloadHash(req.PipelineID, req.ResumeFromCheckpoint, req.MaxPayloadBytesOverride)
	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	traceID := traceIDFromRequest(r)

	// Short TX #1: Load pipeline and source connector, then release DB connection BEFORE acquiring lock/calling network.
	pipe, err := s.store.GetPipeline(r.Context(), scope, req.PipelineID)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeError(w, http.StatusNotFound, "DATASYNC_PIPELINE_NOT_FOUND", "pipeline not found")
			return
		}
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}
	sourceConn, err := s.store.GetConnector(r.Context(), scope, pipe.SourceConnectorID)
	if err != nil {
		writeError(w, http.StatusUnprocessableEntity, "DATASYNC_SOURCE_CONNECTOR_NOT_FOUND", "source connector unavailable")
		return
	}

	// Acquire Redis 7 atomic distributed lock (Fail-Closed -> 503; already held -> 409).
	lockKey := fmt.Sprintf("lock:pipeline:%s:%s", id.TenantID.String(), pipe.ID.String())
	lease, err := s.locker.Acquire(r.Context(), lockKey, s.cfg.RedisLockTTL)
	if err != nil {
		if errors.Is(err, lock.ErrLockHeld) {
			writeError(w, http.StatusConflict, "DATASYNC_PIPELINE_LOCKED", "another sync run is currently active for this pipeline")
			return
		}
		s.metrics.RedisLockErrorsTotal.Add(1)
		writeError(w, http.StatusServiceUnavailable, "DATASYNC_LOCK_UNAVAILABLE", "distributed lock backend unavailable (fail-closed)")
		return
	}
	defer func() {
		relCtx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		_ = s.locker.Release(relCtx, lease)
	}()

	startCursor := pipe.CheckpointCursor
	if strings.TrimSpace(req.ResumeFromCheckpoint) != "" {
		startCursor = strings.TrimSpace(req.ResumeFromCheckpoint)
	}

	// Short TX #2: Idempotency check & create RUNNING run row, immediately releasing DB connection before outbound I/O.
	run, replayed, err := s.store.BeginOrGetSyncRun(r.Context(), scope, model.SyncRun{
		PipelineID:     pipe.ID,
		IdempotencyKey: idemKey,
		PayloadHash:    payloadHash,
		StartCursor:    startCursor,
		TriggeredBy:    id.UserID,
		TraceID:        traceID,
	})
	if err != nil {
		if errors.Is(err, store.ErrIdempotencyConflict) {
			writeError(w, http.StatusConflict, "DATASYNC_IDEMPOTENCY_CONFLICT", "Idempotency-Key already used with a different payload")
			return
		}
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}
	if replayed {
		w.Header().Set("X-Idempotent-Replay", "true")
		writeJSON(w, http.StatusOK, run)
		return
	}

	s.metrics.ActiveSyncRuns.Add(1)
	defer s.metrics.ActiveSyncRuns.Add(-1)

	// Zero DB transactions open during external connector I/O and streaming execution!
	decryptedCreds, err := s.cipher.Decrypt(sourceConn.EncryptedCredentials)
	if err != nil {
		run.Status = model.RunStatusFailed
		run.ErrorCode = "DATASYNC_CREDENTIAL_DECRYPT_ERROR"
		run.ErrorMessage = "failed to decrypt connector credentials"
		_, _ = s.store.CompleteSyncRun(r.Context(), scope, run, false)
		s.metrics.SyncRunsFailed.Add(1)
		writeError(w, http.StatusInternalServerError, run.ErrorCode, run.ErrorMessage)
		return
	}

	adapter, err := s.registry.Get(sourceConn.Protocol)
	if err != nil {
		run.Status = model.RunStatusFailed
		run.ErrorCode = "DATASYNC_UNSUPPORTED_PROTOCOL"
		run.ErrorMessage = err.Error()
		_, _ = s.store.CompleteSyncRun(r.Context(), scope, run, false)
		s.metrics.SyncRunsFailed.Add(1)
		writeError(w, http.StatusUnprocessableEntity, run.ErrorCode, run.ErrorMessage)
		return
	}

	maxPayloadBytes := pipe.MaxPayloadBytes
	if req.MaxPayloadBytesOverride > 0 && req.MaxPayloadBytesOverride < maxPayloadBytes {
		maxPayloadBytes = req.MaxPayloadBytesOverride
	}
	runTimeout := time.Duration(pipe.TimeoutSeconds) * time.Second
	if runTimeout <= 0 {
		runTimeout = s.cfg.DefaultTimeout
	}

	streamCtx, streamCancel := context.WithTimeout(r.Context(), runTimeout)
	defer streamCancel()

	stream, err := adapter.OpenStream(streamCtx, connector.FetchRequest{
		Connector:            sourceConn,
		DecryptedCredentials: decryptedCreds,
		Cursor:               startCursor,
		MaxPayloadBytes:      maxPayloadBytes,
		Timeout:              runTimeout,
		TraceID:              traceID,
	})
	if err != nil {
		run.Status = model.RunStatusFailed
		run.ErrorMessage = security.RedactString(err.Error())
		httpStatus := http.StatusBadGateway
		if errors.Is(err, security.ErrSSRFBlocked) {
			s.metrics.SSRFBlockedTotal.Add(1)
			run.ErrorCode = "DATASYNC_SSRF_BLOCKED"
			httpStatus = http.StatusUnprocessableEntity
		} else if errors.Is(err, connector.ErrHostKeyPinRequired) {
			run.ErrorCode = "DATASYNC_SFTP_HOST_KEY_PIN_REQUIRED"
			httpStatus = http.StatusUnprocessableEntity
		} else {
			run.ErrorCode = "DATASYNC_STREAM_OPEN_FAILED"
		}
		_, _ = s.store.CompleteSyncRun(r.Context(), scope, run, false)
		s.metrics.SyncRunsFailed.Add(1)
		writeError(w, httpStatus, run.ErrorCode, run.ErrorMessage)
		return
	}
	defer stream.Close()

	execRes, execErr := engine.ExecuteStream(streamCtx, stream, engine.ExecuteConfig{
		MaxConcurrency:    pipe.MaxConcurrency,
		ChannelBufferSize: pipe.ChannelBufferSize,
		BatchSize:         pipe.BatchSize,
		MaxPayloadBytes:   maxPayloadBytes,
		Timeout:           runTimeout,
		CheckpointField:   pipe.CheckpointField,
		StartCursor:       startCursor,
		DecimalFields:     pipe.DecimalFields,
	})

	if execErr != nil {
		run.BytesProcessed = execRes.BytesProcessed
		run.ErrorMessage = security.RedactString(execErr.Error())
		httpStatus := http.StatusBadGateway
		switch {
		case errors.Is(execErr, engine.ErrPayloadTooLarge):
			run.Status = model.RunStatusPayloadTooLarge
			run.ErrorCode = "DATASYNC_PAYLOAD_TOO_LARGE"
			httpStatus = http.StatusRequestEntityTooLarge
			s.metrics.SyncRunsTooLarge.Add(1)
		case errors.Is(execErr, context.DeadlineExceeded):
			run.Status = model.RunStatusTimedOut
			run.ErrorCode = "DATASYNC_RUN_TIMED_OUT"
			httpStatus = http.StatusGatewayTimeout
			s.metrics.SyncRunsTimedOut.Add(1)
		default:
			run.Status = model.RunStatusFailed
			run.ErrorCode = "DATASYNC_EXECUTION_FAILED"
			s.metrics.SyncRunsFailed.Add(1)
		}
		completed, _ := s.store.CompleteSyncRun(r.Context(), scope, run, false)
		_ = s.store.InsertAuditEvent(r.Context(), scope, model.AuditEvent{
			EventType:    "SYNC_RUN_FAILED",
			ResourceType: "sync_run",
			ResourceID:   completed.ID.String(),
			ActorUserID:  id.UserID,
			TraceID:      traceID,
			Metadata: map[string]any{
				"pipeline_id":     pipe.ID.String(),
				"status":          string(completed.Status),
				"error_code":      completed.ErrorCode,
				"bytes_processed": completed.BytesProcessed,
			},
		})
		writeJSON(w, httpStatus, map[string]any{
			"error_code": completed.ErrorCode,
			"message":    completed.ErrorMessage,
			"run":        completed,
		})
		return
	}

	// Short TXs #3..N: Persist append-only batch ledger entries, advance checkpoint cursor, and audit event.
	for _, b := range execRes.Batches {
		_ = s.store.InsertSyncBatchLog(r.Context(), scope, model.SyncBatchLog{
			RunID:            run.ID,
			PipelineID:       pipe.ID,
			BatchSeq:         b.BatchSeq,
			RecordsInBatch:   b.RecordsInBatch,
			BytesInBatch:     b.BytesInBatch,
			CheckpointCursor: b.CheckpointCursor,
			DecimalSum:       b.DecimalSum.String(),
			Status:           "COMMITTED",
			TraceID:          traceID,
		})
	}

	run.Status = model.RunStatusSucceeded
	run.EndCursor = execRes.EndCursor
	run.RecordsProcessed = execRes.RecordsProcessed
	run.BytesProcessed = execRes.BytesProcessed
	run.BatchesCompleted = execRes.BatchesCompleted
	run.DecimalChecksum = execRes.DecimalChecksum.String()

	completed, err := s.store.CompleteSyncRun(r.Context(), scope, run, true)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}

	s.metrics.SyncRunsSucceeded.Add(1)
	s.metrics.SyncRecordsTotal.Add(completed.RecordsProcessed)
	s.metrics.SyncBytesTotal.Add(completed.BytesProcessed)

	_ = s.store.InsertAuditEvent(r.Context(), scope, model.AuditEvent{
		EventType:    "SYNC_RUN_SUCCEEDED",
		ResourceType: "sync_run",
		ResourceID:   completed.ID.String(),
		ActorUserID:  id.UserID,
		TraceID:      traceID,
		Metadata: map[string]any{
			"pipeline_id":       pipe.ID.String(),
			"records_processed": completed.RecordsProcessed,
			"bytes_processed":   completed.BytesProcessed,
			"end_cursor":        completed.EndCursor,
			"decimal_checksum":  completed.DecimalChecksum,
		},
	})

	writeJSON(w, http.StatusOK, completed)
}

func (s *Server) handleListSyncRuns(w http.ResponseWriter, r *http.Request) {
	id, _ := auth.FromContext(r.Context())
	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	var pipeID *uuid.UUID
	if raw := strings.TrimSpace(r.URL.Query().Get("pipeline_id")); raw != "" {
		parsed, err := uuid.Parse(raw)
		if err != nil {
			writeError(w, http.StatusBadRequest, "DATASYNC_INVALID_ID", "invalid pipeline_id query parameter")
			return
		}
		pipeID = &parsed
	}
	items, err := s.store.ListSyncRuns(r.Context(), scope, pipeID)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": items, "count": len(items)})
}

func (s *Server) handleGetSyncRun(w http.ResponseWriter, r *http.Request) {
	id, _ := auth.FromContext(r.Context())
	runID, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "DATASYNC_INVALID_ID", "invalid sync run UUID")
		return
	}
	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	run, err := s.store.GetSyncRun(r.Context(), scope, runID)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeError(w, http.StatusNotFound, "DATASYNC_NOT_FOUND", "sync run not found")
			return
		}
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}
	batches, err := s.store.ListSyncBatchLogs(r.Context(), scope, runID)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"run":     run,
		"batches": batches,
	})
}

func (s *Server) handleListAuditEvents(w http.ResponseWriter, r *http.Request) {
	id, _ := auth.FromContext(r.Context())
	scope := store.TenantScope{TenantID: id.TenantID, IsHQSupervisory: id.IsHQSupervisory}
	limit := 100
	if raw := strings.TrimSpace(r.URL.Query().Get("limit")); raw != "" {
		if n, err := strconv.Atoi(raw); err == nil && n > 0 {
			limit = n
		}
	}
	items, err := s.store.ListAuditEvents(r.Context(), scope, limit)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "DATASYNC_STORE_ERROR", security.RedactString(err.Error()))
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": items, "count": len(items)})
}

func computeSyncPayloadHash(pipelineID uuid.UUID, resumeCursor string, maxPayloadOverride int64) string {
	canonical := fmt.Sprintf("pipeline=%s|cursor=%s|max_bytes=%d", pipelineID.String(), strings.TrimSpace(resumeCursor), maxPayloadOverride)
	sum := sha256.Sum256([]byte(canonical))
	return hex.EncodeToString(sum[:])
}

func traceIDFromRequest(r *http.Request) string {
	if tid := strings.TrimSpace(r.Header.Get("X-Trace-Id")); tid != "" {
		return tid
	}
	return uuid.NewString()
}

func decodeJSONBody(r *http.Request, dst any) error {
	dec := json.NewDecoder(io.LimitReader(r.Body, maxControlPlaneBodyBytes))
	dec.UseNumber()
	return dec.Decode(dst)
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func writeError(w http.ResponseWriter, status int, code, message string) {
	writeJSON(w, status, map[string]any{
		"error_code": code,
		"message":    message,
	})
}
