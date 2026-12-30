package engine

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"strings"
	"sync"
	"time"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/data/datasync/internal/model"
)

var (
	// ErrPayloadTooLarge indicates streamed bytes exceeded MaxPayloadBytes (HTTP 413, zero full-body OOM).
	ErrPayloadTooLarge = errors.New("streaming payload exceeded max_payload_bytes limit")
)

// BatchResult holds the processed summary of one bounded batch.
type BatchResult struct {
	BatchSeq         int
	RecordsInBatch   int
	BytesInBatch     int64
	CheckpointCursor string
	DecimalSum       model.ExactDecimal
}

// ExecuteResult summarizes a completed streaming pipeline execution.
type ExecuteResult struct {
	RecordsProcessed int64
	BytesProcessed   int64
	BatchesCompleted int
	EndCursor        string
	DecimalChecksum  model.ExactDecimal
	Batches          []BatchResult
}

// BatchWorkItem is sent from the streaming producer to the bounded worker pool via a backpressured channel.
type BatchWorkItem struct {
	BatchSeq int
	Lines    [][]byte
	Bytes    int64
}

// ExecuteConfig configures bounded concurrency, backpressure, streaming byte limit, and exact decimal fields.
type ExecuteConfig struct {
	MaxConcurrency    int
	ChannelBufferSize int
	BatchSize         int
	MaxPayloadBytes   int64
	Timeout           time.Duration
	CheckpointField   string
	StartCursor       string
	DecimalFields     []string
}

// ExecuteStream reads an NDJSON stream with strict byte-cap enforcement (never buffers the entire payload),
// fans out batches through a bounded backpressure channel to a bounded worker pool, preserves all decimal
// fields as exact arbitrary-precision decimals (zero float64), and tracks the latest checkpoint cursor.
func ExecuteStream(parentCtx context.Context, stream io.Reader, cfg ExecuteConfig) (ExecuteResult, error) {
	if cfg.MaxConcurrency < 1 {
		cfg.MaxConcurrency = 4
	}
	if cfg.ChannelBufferSize < 1 {
		cfg.ChannelBufferSize = 16
	}
	if cfg.BatchSize < 1 {
		cfg.BatchSize = 100
	}
	if cfg.MaxPayloadBytes < 1 {
		cfg.MaxPayloadBytes = 10 * 1024 * 1024
	}
	if cfg.CheckpointField == "" {
		cfg.CheckpointField = "cursor"
	}

	ctx := parentCtx
	var cancel context.CancelFunc
	if cfg.Timeout > 0 {
		ctx, cancel = context.WithTimeout(parentCtx, cfg.Timeout)
	} else {
		ctx, cancel = context.WithCancel(parentCtx)
	}
	defer cancel()

	// Bounded channel enforces backpressure between streaming reader and worker pool.
	workCh := make(chan BatchWorkItem, cfg.ChannelBufferSize)
	resultCh := make(chan BatchResult, cfg.ChannelBufferSize)

	var (
		errOnce  sync.Once
		firstErr error
	)
	recordErr := func(err error) {
		if err == nil {
			return
		}
		errOnce.Do(func() {
			firstErr = err
			cancel()
		})
	}

	// Start bounded worker pool.
	var workersWG sync.WaitGroup
	for w := 0; w < cfg.MaxConcurrency; w++ {
		workersWG.Add(1)
		go func() {
			defer workersWG.Done()
			for item := range workCh {
				res, err := processBatch(ctx, item, cfg.CheckpointField, cfg.DecimalFields)
				if err != nil {
					recordErr(err)
					return
				}
				select {
				case resultCh <- res:
				case <-ctx.Done():
					recordErr(ctx.Err())
					return
				}
			}
		}()
	}

	// Collector goroutine aggregates batch results deterministically by BatchSeq.
	var (
		collectWG sync.WaitGroup
		collected []BatchResult
	)
	collectWG.Add(1)
	go func() {
		defer collectWG.Done()
		for res := range resultCh {
			collected = append(collected, res)
		}
	}()

	// Streaming producer with strict byte-cap enforcement (zero full-body buffering).
	var totalBytes int64
	reader := bufio.NewReaderSize(stream, 32*1024)
	batchSeq := 0
	batchLines := make([][]byte, 0, cfg.BatchSize)
	var batchBytes int64

	flushBatch := func() bool {
		if len(batchLines) == 0 {
			return true
		}
		batchSeq++
		item := BatchWorkItem{
			BatchSeq: batchSeq,
			Lines:    batchLines,
			Bytes:    batchBytes,
		}
		batchLines = make([][]byte, 0, cfg.BatchSize)
		batchBytes = 0
		select {
		case workCh <- item:
			return true
		case <-ctx.Done():
			recordErr(ctx.Err())
			return false
		}
	}

	for {
		select {
		case <-ctx.Done():
			recordErr(ctx.Err())
			goto finish
		default:
		}

		// Bound single line read to remaining allowed bytes + 1 so a single gigantic line cannot OOM.
		remaining := cfg.MaxPayloadBytes - totalBytes
		line, err := readLineBounded(reader, remaining+1)
		if len(line) > 0 {
			totalBytes += int64(len(line))
			if totalBytes > cfg.MaxPayloadBytes {
				recordErr(fmt.Errorf("%w: exceeded %d bytes", ErrPayloadTooLarge, cfg.MaxPayloadBytes))
				goto finish
			}
			trimmed := bytes.TrimSpace(line)
			if len(trimmed) > 0 {
				cp := make([]byte, len(trimmed))
				copy(cp, trimmed)
				batchLines = append(batchLines, cp)
				batchBytes += int64(len(line))
				if len(batchLines) >= cfg.BatchSize {
					if !flushBatch() {
						goto finish
					}
				}
			}
		}

		if err != nil {
			if errors.Is(err, io.EOF) {
				flushBatch()
				break
			}
			if errors.Is(err, ErrPayloadTooLarge) {
				recordErr(fmt.Errorf("%w: exceeded %d bytes", ErrPayloadTooLarge, cfg.MaxPayloadBytes))
				goto finish
			}
			recordErr(fmt.Errorf("stream read error: %w", err))
			goto finish
		}
	}

finish:
	close(workCh)
	workersWG.Wait()
	close(resultCh)
	collectWG.Wait()

	if firstErr != nil {
		return ExecuteResult{BytesProcessed: totalBytes}, firstErr
	}

	// Sort batches by BatchSeq so checkpoint cursor advancement is 100% deterministic.
	sortBatchesBySeq(collected)

	final := ExecuteResult{
		BytesProcessed:  totalBytes,
		BatchesCompleted: len(collected),
		EndCursor:       cfg.StartCursor,
		DecimalChecksum: model.ZeroDecimal(),
		Batches:         collected,
	}
	for _, b := range collected {
		final.RecordsProcessed += int64(b.RecordsInBatch)
		final.DecimalChecksum = final.DecimalChecksum.Add(b.DecimalSum)
		if b.CheckpointCursor != "" {
			final.EndCursor = b.CheckpointCursor
		}
	}
	return final, nil
}

// readLineBounded reads up to maxBytes until '\n' or EOF without allocating unbounded buffers.
func readLineBounded(r *bufio.Reader, maxBytes int64) ([]byte, error) {
	if maxBytes <= 0 {
		return nil, ErrPayloadTooLarge
	}
	var buf []byte
	for {
		frag, err := r.ReadSlice('\n')
		buf = append(buf, frag...)
		if int64(len(buf)) > maxBytes {
			return buf, ErrPayloadTooLarge
		}
		if err == nil {
			return buf, nil
		}
		if errors.Is(err, bufio.ErrBufferFull) {
			continue
		}
		return buf, err
	}
}

func processBatch(ctx context.Context, item BatchWorkItem, checkpointField string, decimalFields []string) (BatchResult, error) {
	sum := model.ZeroDecimal()
	lastCursor := ""

	for idx, rawLine := range item.Lines {
		select {
		case <-ctx.Done():
			return BatchResult{}, ctx.Err()
		default:
		}

		// Use json.Decoder with UseNumber() so numeric values NEVER touch float64!
		dec := json.NewDecoder(bytes.NewReader(rawLine))
		dec.UseNumber()

		var record map[string]any
		if err := dec.Decode(&record); err != nil {
			return BatchResult{}, fmt.Errorf("batch %d record %d invalid JSON: %w", item.BatchSeq, idx, err)
		}

		if curVal, ok := record[checkpointField]; ok && curVal != nil {
			switch typed := curVal.(type) {
			case string:
				if strings.TrimSpace(typed) != "" {
					lastCursor = strings.TrimSpace(typed)
				}
			case json.Number:
				lastCursor = typed.String()
			default:
				lastCursor = fmt.Sprintf("%v", typed)
			}
		}

		for _, field := range decimalFields {
			rawVal, exists := record[field]
			if !exists || rawVal == nil {
				continue
			}
			var decStr string
			switch typed := rawVal.(type) {
			case string:
				decStr = typed
			case json.Number:
				decStr = typed.String()
			default:
				return BatchResult{}, fmt.Errorf("decimal field %q must be string or JSON number, got %T", field, rawVal)
			}
			exact, err := model.ParseExactDecimal(decStr)
			if err != nil {
				return BatchResult{}, fmt.Errorf("invalid exact decimal in field %q: %w", field, err)
			}
			sum = sum.Add(exact)
		}
	}

	return BatchResult{
		BatchSeq:         item.BatchSeq,
		RecordsInBatch:   len(item.Lines),
		BytesInBatch:     item.Bytes,
		CheckpointCursor: lastCursor,
		DecimalSum:       sum,
	}, nil
}

func sortBatchesBySeq(batches []BatchResult) {
	for i := 1; i < len(batches); i++ {
		key := batches[i]
		j := i - 1
		for j >= 0 && batches[j].BatchSeq > key.BatchSeq {
			batches[j+1] = batches[j]
			j--
		}
		batches[j+1] = key
	}
}
