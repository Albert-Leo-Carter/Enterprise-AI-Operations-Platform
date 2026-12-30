package connector

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/security"
)

// HTTPRESTAdapter connects to external HTTP/REST data sources with strict SSRF protection
// and streaming response bodies (no redirects, no env proxies).
type HTTPRESTAdapter struct {
	ssrfGuard *security.SSRFGuard
}

func NewHTTPRESTAdapter(ssrfGuard *security.SSRFGuard) *HTTPRESTAdapter {
	return &HTTPRESTAdapter{ssrfGuard: ssrfGuard}
}

func (a *HTTPRESTAdapter) Protocol() model.ConnectorProtocol {
	return model.ProtocolHTTPREST
}

func (a *HTTPRESTAdapter) Validate(ctx context.Context, c model.Connector, _ bool) error {
	_, _, err := a.ssrfGuard.ValidateURL(ctx, c.Endpoint)
	return err
}

func (a *HTTPRESTAdapter) TestConnection(ctx context.Context, req FetchRequest) error {
	u, _, err := a.ssrfGuard.ValidateURL(ctx, req.Connector.Endpoint)
	if err != nil {
		return err
	}
	timeout := req.Timeout
	if timeout <= 0 {
		timeout = 10 * time.Second
	}
	client := a.ssrfGuard.NewSafeHTTPClient(timeout)
	httpReq, err := http.NewRequestWithContext(ctx, http.MethodGet, u.String(), nil)
	if err != nil {
		return err
	}
	applyHTTPCredentials(httpReq, req.DecryptedCredentials)
	if req.TraceID != "" {
		httpReq.Header.Set("X-Trace-Id", req.TraceID)
	}
	resp, err := client.Do(httpReq)
	if err != nil {
		return fmt.Errorf("HTTP connector probe failed: %w", err)
	}
	defer resp.Body.Close()
	_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))

	if resp.StatusCode >= 300 && resp.StatusCode < 400 {
		return fmt.Errorf("%w: outbound HTTP redirect (%d) is forbidden", security.ErrSSRFBlocked, resp.StatusCode)
	}
	if resp.StatusCode >= 400 {
		return fmt.Errorf("HTTP connector returned status %d", resp.StatusCode)
	}
	return nil
}

func (a *HTTPRESTAdapter) OpenStream(ctx context.Context, req FetchRequest) (io.ReadCloser, error) {
	u, _, err := a.ssrfGuard.ValidateURL(ctx, req.Connector.Endpoint)
	if err != nil {
		return nil, err
	}
	if req.Cursor != "" {
		q := u.Query()
		q.Set("cursor", req.Cursor)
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
	httpReq.Header.Set("Accept", "application/x-ndjson, application/json")
	applyHTTPCredentials(httpReq, req.DecryptedCredentials)
	if req.TraceID != "" {
		httpReq.Header.Set("X-Trace-Id", req.TraceID)
	}

	resp, err := client.Do(httpReq)
	if err != nil {
		return nil, fmt.Errorf("HTTP stream open failed: %w", err)
	}
	if resp.StatusCode >= 300 && resp.StatusCode < 400 {
		resp.Body.Close()
		return nil, fmt.Errorf("%w: outbound HTTP redirect (%d) is forbidden", security.ErrSSRFBlocked, resp.StatusCode)
	}
	if resp.StatusCode >= 400 {
		resp.Body.Close()
		return nil, fmt.Errorf("HTTP stream returned status %d", resp.StatusCode)
	}
	return resp.Body, nil
}

func applyHTTPCredentials(req *http.Request, rawCreds string) {
	trimmed := strings.TrimSpace(rawCreds)
	if trimmed == "" {
		return
	}
	var credMap map[string]string
	if err := json.Unmarshal([]byte(trimmed), &credMap); err == nil {
		if tok := strings.TrimSpace(credMap["bearer_token"]); tok != "" {
			req.Header.Set("Authorization", "Bearer "+tok)
		} else if apiKey := strings.TrimSpace(credMap["api_key"]); apiKey != "" {
			headerName := strings.TrimSpace(credMap["api_key_header"])
			if headerName == "" {
				headerName = "X-API-Key"
			}
			req.Header.Set(headerName, apiKey)
		} else if user := credMap["username"]; user != "" {
			req.SetBasicAuth(user, credMap["password"])
		}
		return
	}
	// Fallback: treat raw string as bearer token if not JSON.
	if _, err := url.Parse(trimmed); err == nil {
		req.Header.Set("Authorization", "Bearer "+trimmed)
	}
}
