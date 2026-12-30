package engine

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"
)

func TestExecuteStreamExactDecimalPrecisionAndCheckpoint(t *testing.T) {
	// 100 records each with amount "10000000000000000.000001" (exceeds float64 53-bit precision).
	// Exact sum MUST be "1000000000000000000.000100".
	var sb strings.Builder
	for i := 1; i <= 100; i++ {
		fmt.Fprintf(&sb, `{"cursor":"cur-%04d","amount":"10000000000000000.000001"}`+"\n", i)
	}

	res, err := ExecuteStream(context.Background(), strings.NewReader(sb.String()), ExecuteConfig{
		MaxConcurrency:    4,
		ChannelBufferSize: 2,
		BatchSize:         7,
		MaxPayloadBytes:   1 << 20,
		Timeout:           10 * time.Second,
		CheckpointField:   "cursor",
		DecimalFields:     []string{"amount"},
	})
	if err != nil {
		t.Fatalf("ExecuteStream failed: %v", err)
	}

	if res.RecordsProcessed != 100 {
		t.Fatalf("expected 100 records, got %d", res.RecordsProcessed)
	}
	if res.EndCursor != "cur-0100" {
		t.Fatalf("expected EndCursor cur-0100, got %q", res.EndCursor)
	}
	const wantChecksum = "1000000000000000000.000100"
	if res.DecimalChecksum.String() != wantChecksum {
		t.Fatalf("exact decimal drift detected: got %s, want %s", res.DecimalChecksum.String(), wantChecksum)
	}
}

func TestExecuteStreamPayloadTooLargeAbortsWithoutOOM(t *testing.T) {
	// Stream 10 KB of NDJSON with MaxPayloadBytes = 2048 -> must fail with ErrPayloadTooLarge.
	var sb strings.Builder
	pad := strings.Repeat("A", 200)
	for i := 1; i <= 50; i++ {
		fmt.Fprintf(&sb, `{"cursor":"c-%d","pad":"%s"}`+"\n", i, pad)
	}

	_, err := ExecuteStream(context.Background(), strings.NewReader(sb.String()), ExecuteConfig{
		MaxConcurrency:    2,
		ChannelBufferSize: 2,
		BatchSize:         5,
		MaxPayloadBytes:   2048,
		Timeout:           5 * time.Second,
		CheckpointField:   "cursor",
	})
	if !errors.Is(err, ErrPayloadTooLarge) {
		t.Fatalf("expected ErrPayloadTooLarge, got %v", err)
	}
}
