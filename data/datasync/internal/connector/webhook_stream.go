package connector

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"time"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/security"
)

// WebhookStreamAdapter consumes chunked NDJSON / SSE-like webhook streams with SSRF protection.
type WebhookStreamAdapter struct {
	ssrfGuard *security.SSRFGuard
}

func NewWebhookStreamAdapter(ssrfGuard *security.SSRFGuard) *WebhookStreamAdapter {
	return &WebhookStreamAdapter{ssrfGuard: ssrfGuard}
}

func (a *WebhookStreamAdapter) Protocol() model.ConnectorProtocol {
	return model.ProtocolWebhookStream
}

func (a *WebhookStreamAdapter) Validate(ctx context.Context, c model.Connector, _ bool) error {
	_, _, err := a.ssrfGuard.ValidateURL(ctx, c.Endpoint)
	return err
}

func (a *WebhookStreamAdapter) TestConnection(ctx context.Context, req FetchRequest) error {
	u, _, err := a.ssrfGuard.ValidateURL(ctx, req.Connector.Endpoint)
	if err != nil {
		return err
	}
	timeout := req.Timeout
	if timeout <= 0 {
		timeout = 10 * time.Second
	}
	client := a.ssrfGuard.NewSafeHTTPClient(timeout)
	httpReq, err := http.NewRequestWithContext(ctx, http.MethodHead, u.String(), nil)
	if err != nil {
		return err
	}
	applyHTTPCredentials(httpReq, req.DecryptedCredentials)
	resp, err := client.Do(httpReq)
	if err != nil {
		return fmt.Errorf("webhook stream probe failed: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 && resp.StatusCode < 400 {
		return fmt.Errorf("%w: outbound webhook redirect (%d) is forbidden", security.ErrSSRFBlocked, resp.StatusCode)
	}
	if resp.StatusCode >= 400 {
		return fmt.Errorf("webhook stream returned status %d", resp.StatusCode)
	}
	return nil
}

func (a *WebhookStreamAdapter) OpenStream(ctx context.Context, req FetchRequest) (io.ReadCloser, error) {
	u, _, err := a.ssrfGuard.ValidateURL(ctx, req.Connector.Endpoint)
	if err != nil {
		return nil, err
	}
	if req.Cursor != "" {
		q := u.Query()
		q.Set("since", req.Cursor)
		u.RawQuery = q.Encode()
	}
	timeout := req.Timeout
	if timeout <= 0 {
		timeout = 60 * time.Second
	}
	client := a.ssrfGuard.NewSafeHTTPClient(timeout)
	httpReq, err := http.NewRequestWithContext(ctx, http.MethodGet, u.String(), nil)
	if err != nil {
		return nil, err
	}
	httpReq.Header.Set("Accept", "application/x-ndjson")
	applyHTTPCredentials(httpReq, req.DecryptedCredentials)
	if req.TraceID != "" {
		httpReq.Header.Set("X-Trace-Id", req.TraceID)
	}
	resp, err := client.Do(httpReq)
	if err != nil {
		return nil, fmt.Errorf("webhook stream open failed: %w", err)
	}
	if resp.StatusCode >= 300 && resp.StatusCode < 400 {
		resp.Body.Close()
		return nil, fmt.Errorf("%w: outbound webhook redirect (%d) is forbidden", security.ErrSSRFBlocked, resp.StatusCode)
	}
	if resp.StatusCode >= 400 {
		resp.Body.Close()
		return nil, fmt.Errorf("webhook stream returned status %d", resp.StatusCode)
	}
	return resp.Body, nil
}
