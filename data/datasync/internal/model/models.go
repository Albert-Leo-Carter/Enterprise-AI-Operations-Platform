package model

import (
	"fmt"
	"math/big"
	"strings"
	"time"

	"github.com/google/uuid"
)

// ConnectorProtocol enumerates supported Connector Hub protocols.
type ConnectorProtocol string

const (
	ProtocolHTTPREST      ConnectorProtocol = "HTTP_REST"
	ProtocolSFTP          ConnectorProtocol = "SFTP"
	ProtocolWebhookStream ConnectorProtocol = "WEBHOOK_STREAM"
	ProtocolMock          ConnectorProtocol = "MOCK"
)

// ValidProtocol returns true if p is a supported connector protocol.
func ValidProtocol(p ConnectorProtocol) bool {
	switch p {
	case ProtocolHTTPREST, ProtocolSFTP, ProtocolWebhookStream, ProtocolMock:
		return true
	default:
		return false
	}
}

// SyncRunStatus enumerates lifecycle states of a DataSync run.
type SyncRunStatus string

const (
	RunStatusRunning         SyncRunStatus = "RUNNING"
	RunStatusSucceeded       SyncRunStatus = "SUCCEEDED"
	RunStatusFailed          SyncRunStatus = "FAILED"
	RunStatusPayloadTooLarge SyncRunStatus = "PAYLOAD_TOO_LARGE"
	RunStatusTimedOut        SyncRunStatus = "TIMED_OUT"
)

// Connector represents a registered Connector Hub endpoint.
type Connector struct {
	ID                       uuid.UUID         `json:"id"`
	TenantID                 uuid.UUID         `json:"tenant_id"`
	Name                     string            `json:"name"`
	Protocol                 ConnectorProtocol `json:"protocol"`
	Endpoint                 string            `json:"endpoint"`
	HostKeyFingerprintSHA256 string            `json:"host_key_fingerprint_sha256,omitempty"`
	EncryptedCredentials     string            `json:"-"`
	HasCredentials           bool              `json:"has_credentials"`
	Config                   map[string]any    `json:"config"`
	Enabled                  bool              `json:"enabled"`
	CreatedBy                uuid.UUID         `json:"created_by"`
	CreatedAt                time.Time         `json:"created_at"`
	UpdatedAt                time.Time         `json:"updated_at"`
}

// Pipeline represents a streaming DataSync pipeline configuration.
type Pipeline struct {
	ID                uuid.UUID  `json:"id"`
	TenantID          uuid.UUID  `json:"tenant_id"`
	Name              string     `json:"name"`
	SourceConnectorID uuid.UUID  `json:"source_connector_id"`
	TargetConnectorID *uuid.UUID `json:"target_connector_id,omitempty"`
	MaxConcurrency    int        `json:"max_concurrency"`
	ChannelBufferSize int        `json:"channel_buffer_size"`
	BatchSize         int        `json:"batch_size"`
	MaxPayloadBytes   int64      `json:"max_payload_bytes"`
	TimeoutSeconds    int        `json:"timeout_seconds"`
	CheckpointField   string     `json:"checkpoint_field"`
	CheckpointCursor  string     `json:"checkpoint_cursor"`
	DecimalFields     []string   `json:"decimal_fields"`
	Enabled           bool       `json:"enabled"`
	CreatedBy         uuid.UUID  `json:"created_by"`
	CreatedAt         time.Time  `json:"created_at"`
	UpdatedAt         time.Time  `json:"updated_at"`
}

// SyncRun represents an idempotent execution of a DataSync pipeline.
type SyncRun struct {
	ID               uuid.UUID     `json:"id"`
	TenantID         uuid.UUID     `json:"tenant_id"`
	PipelineID       uuid.UUID     `json:"pipeline_id"`
	IdempotencyKey   string        `json:"idempotency_key"`
	PayloadHash      string        `json:"payload_hash"`
	Status           SyncRunStatus `json:"status"`
	StartCursor      string        `json:"start_cursor"`
	EndCursor        string        `json:"end_cursor"`
	RecordsProcessed int64         `json:"records_processed"`
	BytesProcessed   int64         `json:"bytes_processed"`
	BatchesCompleted int           `json:"batches_completed"`
	DecimalChecksum  string        `json:"decimal_checksum"`
	ErrorCode        string        `json:"error_code,omitempty"`
	ErrorMessage     string        `json:"error_message,omitempty"`
	TriggeredBy      uuid.UUID     `json:"triggered_by"`
	TraceID          string        `json:"trace_id"`
	StartedAt        time.Time     `json:"started_at"`
	FinishedAt       *time.Time    `json:"finished_at,omitempty"`
}

// SyncBatchLog is an append-only ledger entry for each committed batch.
type SyncBatchLog struct {
	ID               uuid.UUID `json:"id"`
	TenantID         uuid.UUID `json:"tenant_id"`
	RunID            uuid.UUID `json:"run_id"`
	PipelineID       uuid.UUID `json:"pipeline_id"`
	BatchSeq         int       `json:"batch_seq"`
	RecordsInBatch   int       `json:"records_in_batch"`
	BytesInBatch     int64     `json:"bytes_in_batch"`
	CheckpointCursor string    `json:"checkpoint_cursor"`
	DecimalSum       string    `json:"decimal_sum"`
	Status           string    `json:"status"`
	TraceID          string    `json:"trace_id"`
	CreatedAt        time.Time `json:"created_at"`
}

// AuditEvent is an append-only security/operations audit log entry.
type AuditEvent struct {
	ID           uuid.UUID      `json:"id"`
	TenantID     uuid.UUID      `json:"tenant_id"`
	EventType    string         `json:"event_type"`
	ResourceType string         `json:"resource_type"`
	ResourceID   string         `json:"resource_id"`
	ActorUserID  uuid.UUID      `json:"actor_user_id"`
	TraceID      string         `json:"trace_id"`
	Metadata     map[string]any `json:"metadata"`
	CreatedAt    time.Time      `json:"created_at"`
}

// ExactDecimal represents an arbitrary-precision base-10 decimal number without float64 loss.
type ExactDecimal struct {
	unscaled *big.Int
	scale    int
}

// ZeroDecimal returns an ExactDecimal with value 0.
func ZeroDecimal() ExactDecimal {
	return ExactDecimal{unscaled: big.NewInt(0), scale: 0}
}

// ParseExactDecimal parses a canonical decimal string (e.g., "-123456789012345678.901234")
// without ever converting through float64.
func ParseExactDecimal(raw string) (ExactDecimal, error) {
	s := strings.TrimSpace(raw)
	if s == "" {
		return ExactDecimal{}, fmt.Errorf("empty decimal string")
	}
	if strings.ContainsAny(s, "eE") {
		return ExactDecimal{}, fmt.Errorf("scientific notation is not allowed for exact decimal: %q", raw)
	}

	neg := false
	switch s[0] {
	case '-':
		neg = true
		s = s[1:]
	case '+':
		s = s[1:]
	}
	if s == "" {
		return ExactDecimal{}, fmt.Errorf("invalid decimal string: %q", raw)
	}

	parts := strings.Split(s, ".")
	if len(parts) > 2 {
		return ExactDecimal{}, fmt.Errorf("multiple decimal points in %q", raw)
	}

	intPart := parts[0]
	fracPart := ""
	if len(parts) == 2 {
		fracPart = parts[1]
	}
	if intPart == "" && fracPart == "" {
		return ExactDecimal{}, fmt.Errorf("invalid decimal string: %q", raw)
	}

	digits := intPart + fracPart
	for i := 0; i < len(digits); i++ {
		if digits[i] < '0' || digits[i] > '9' {
			return ExactDecimal{}, fmt.Errorf("invalid character in decimal %q", raw)
		}
	}

	val, ok := new(big.Int).SetString(digits, 10)
	if !ok {
		return ExactDecimal{}, fmt.Errorf("failed to parse decimal digits %q", raw)
	}
	if neg && val.Sign() != 0 {
		val.Neg(val)
	}

	return ExactDecimal{
		unscaled: val,
		scale:    len(fracPart),
	}, nil
}

// Add returns the exact sum of d and other without precision loss.
func (d ExactDecimal) Add(other ExactDecimal) ExactDecimal {
	a := d.unscaled
	if a == nil {
		a = big.NewInt(0)
	}
	b := other.unscaled
	if b == nil {
		b = big.NewInt(0)
	}

	scale := d.scale
	aScaled := new(big.Int).Set(a)
	bScaled := new(big.Int).Set(b)

	if d.scale < other.scale {
		scale = other.scale
		factor := pow10(other.scale - d.scale)
		aScaled.Mul(aScaled, factor)
	} else if other.scale < d.scale {
		factor := pow10(d.scale - other.scale)
		bScaled.Mul(bScaled, factor)
	}

	sum := new(big.Int).Add(aScaled, bScaled)
	return ExactDecimal{unscaled: sum, scale: scale}
}

// String formats the exact decimal preserving all fractional digits.
func (d ExactDecimal) String() string {
	if d.unscaled == nil {
		return "0"
	}
	neg := d.unscaled.Sign() < 0
	abs := new(big.Int).Abs(d.unscaled).String()

	if d.scale == 0 {
		if neg {
			return "-" + abs
		}
		return abs
	}

	if len(abs) <= d.scale {
		abs = strings.Repeat("0", d.scale-len(abs)+1) + abs
	}
	split := len(abs) - d.scale
	res := abs[:split] + "." + abs[split:]
	if neg {
		return "-" + res
	}
	return res
}

func pow10(n int) *big.Int {
	return new(big.Int).Exp(big.NewInt(10), big.NewInt(int64(n)), nil)
}
