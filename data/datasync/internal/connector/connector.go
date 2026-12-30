package connector

import (
	"context"
	"errors"
	"fmt"
	"io"
	"strings"
	"time"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/security"
)

var (
	// ErrHostKeyPinRequired is returned when SFTP host key SHA-256 fingerprint pinning is missing/invalid (HTTP 422).
	ErrHostKeyPinRequired = errors.New("SFTP connector requires a valid SHA256 host key fingerprint in non-dev environments")
	// ErrUnsupportedProtocol is returned for unknown connector protocols (HTTP 422).
	ErrUnsupportedProtocol = errors.New("unsupported connector protocol")
)

// FetchRequest carries streaming extraction parameters for an outbound connector call.
type FetchRequest struct {
	Connector            model.Connector
	DecryptedCredentials string
	Cursor               string
	MaxPayloadBytes      int64
	Timeout              time.Duration
	TraceID              string
}

// Adapter defines the unified Connector Hub protocol plugin abstraction.
type Adapter interface {
	Protocol() model.ConnectorProtocol
	Validate(ctx context.Context, c model.Connector, isDev bool) error
	TestConnection(ctx context.Context, req FetchRequest) error
	OpenStream(ctx context.Context, req FetchRequest) (io.ReadCloser, error)
}

// Registry maps each ConnectorProtocol to its Adapter implementation.
type Registry struct {
	adapters map[model.ConnectorProtocol]Adapter
}

// NewDefaultRegistry wires all built-in EAOP Connector Hub adapters.
func NewDefaultRegistry(ssrfGuard *security.SSRFGuard) *Registry {
	r := &Registry{
		adapters: make(map[model.ConnectorProtocol]Adapter, 4),
	}
	r.Register(NewHTTPRESTAdapter(ssrfGuard))
	r.Register(NewSFTPAdapter(ssrfGuard))
	r.Register(NewWebhookStreamAdapter(ssrfGuard))
	r.Register(NewMockAdapter())
	return r
}

// Register adds or replaces a protocol adapter.
func (r *Registry) Register(a Adapter) {
	r.adapters[a.Protocol()] = a
}

// Get retrieves the adapter for a protocol.
func (r *Registry) Get(proto model.ConnectorProtocol) (Adapter, error) {
	a, ok := r.adapters[proto]
	if !ok {
		return nil, fmt.Errorf("%w: %q", ErrUnsupportedProtocol, proto)
	}
	return a, nil
}

// ValidateConnector validates a connector specification via its protocol adapter.
func (r *Registry) ValidateConnector(ctx context.Context, c model.Connector, isDev bool) error {
	if strings.TrimSpace(c.Name) == "" {
		return errors.New("connector name is required")
	}
	if !model.ValidProtocol(c.Protocol) {
		return fmt.Errorf("%w: %q", ErrUnsupportedProtocol, c.Protocol)
	}
	a, err := r.Get(c.Protocol)
	if err != nil {
		return err
	}
	return a.Validate(ctx, c, isDev)
}
