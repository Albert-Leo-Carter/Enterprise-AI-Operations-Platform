package connector

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"strconv"
	"strings"
	"time"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
)

// MockAdapter generates deterministic streaming NDJSON records for dry-runs, load tests, and CI.
type MockAdapter struct{}

func NewMockAdapter() *MockAdapter {
	return &MockAdapter{}
}

func (a *MockAdapter) Protocol() model.ConnectorProtocol {
	return model.ProtocolMock
}

func (a *MockAdapter) Validate(_ context.Context, _ model.Connector, _ bool) error {
	return nil
}

func (a *MockAdapter) TestConnection(_ context.Context, _ FetchRequest) error {
	return nil
}

func (a *MockAdapter) OpenStream(ctx context.Context, req FetchRequest) (io.ReadCloser, error) {
	// Support explicit inline NDJSON payload via config["inline_ndjson"] for deterministic tests.
	if raw, ok := req.Connector.Config["inline_ndjson"].(string); ok && raw != "" {
		return io.NopCloser(strings.NewReader(raw)), nil
	}

	recordCount := 10
	if v, ok := req.Connector.Config["record_count"]; ok {
		switch n := v.(type) {
		case float64:
			recordCount = int(n)
		case int:
			recordCount = n
		case json.Number:
			if parsed, err := n.Int64(); err == nil {
				recordCount = int(parsed)
			}
		}
	}
	if recordCount < 0 {
		recordCount = 0
	}

	paddingBytes := 0
	if v, ok := req.Connector.Config["padding_bytes"]; ok {
		switch n := v.(type) {
		case float64:
			paddingBytes = int(n)
		case int:
			paddingBytes = n
		case json.Number:
			if parsed, err := n.Int64(); err == nil {
				paddingBytes = int(parsed)
			}
		}
	}

	delayMs := 0
	if v, ok := req.Connector.Config["delay_ms_per_record"]; ok {
		switch n := v.(type) {
		case float64:
			delayMs = int(n)
		case int:
			delayMs = n
		}
	}

	startSeq := 1
	if strings.HasPrefix(req.Cursor, "cur-") {
		if n, err := strconv.Atoi(strings.TrimPrefix(req.Cursor, "cur-")); err == nil && n >= 0 {
			startSeq = n + 1
		}
	}

	pr, pw := io.Pipe()
	go func() {
		defer pw.Close()
		pad := ""
		if paddingBytes > 0 {
			pad = strings.Repeat("X", paddingBytes)
		}
		for i := startSeq; i < startSeq+recordCount; i++ {
			select {
			case <-ctx.Done():
				_ = pw.CloseWithError(ctx.Err())
				return
			default:
			}
			if delayMs > 0 {
				t := time.NewTimer(time.Duration(delayMs) * time.Millisecond)
				select {
				case <-ctx.Done():
					t.Stop()
					_ = pw.CloseWithError(ctx.Err())
					return
				case <-t.C:
				}
			}
			// High-precision decimal string (beyond float64 53-bit mantissa) to prove zero precision loss.
			line := fmt.Sprintf(`{"cursor":"cur-%06d","amount":"10000000000000000.000001","seq":%d,"pad":"%s"}`+"\n", i, i, pad)
			if _, err := pw.Write([]byte(line)); err != nil {
				return
			}
		}
	}()

	return pr, nil
}
