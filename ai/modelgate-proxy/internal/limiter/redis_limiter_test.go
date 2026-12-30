package limiter

import (
	"context"
	"errors"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/google/uuid"
)

func TestPrefixEnforcement(t *testing.T) {
	if _, err := NewRedisLimiter("", "eaop:other:", true, DefaultLimits()); err == nil {
		t.Fatal("expected error when prefix does not start with eaop:modelgate:")
	}
	rl, err := NewRedisLimiter("", "eaop:modelgate:", false, DefaultLimits())
	if err != nil {
		t.Fatalf("unexpected constructor error: %v", err)
	}
	k, err := rl.MakeKey("conc", "tenant-1")
	if err != nil || !strings.HasPrefix(k, RequiredPrefix) {
		t.Fatalf("unexpected key %q (err=%v)", k, err)
	}
}

func TestFailClosedWhenRedisUnreachable(t *testing.T) {
	rl, err := NewRedisLimiter("redis://127.0.0.1:1/6", RequiredPrefix, true, DefaultLimits())
	if err != nil {
		t.Fatalf("unexpected constructor error: %v", err)
	}
	defer func() { _ = rl.Close() }()

	ctx := context.Background()
	if err := rl.ProbeHealth(ctx); !errors.Is(err, ErrLimiterUnavailable) {
		t.Fatalf("expected ErrLimiterUnavailable from ProbeHealth, got: %v", err)
	}
	if _, err := rl.Acquire(ctx, uuid.New(), uuid.New()); !errors.Is(err, ErrLimiterUnavailable) {
		t.Fatalf("expected ErrLimiterUnavailable from Acquire, got: %v", err)
	}
}

func TestInMemoryTwoPhaseCheckAllBeforeWriteAndIdempotentRelease(t *testing.T) {
	limits := Limits{
		TenantRPM:         10,
		UserRPM:           10,
		TenantConcurrency: 2,
		UserConcurrency:   2,
		RPMTTLSeconds:     120,
		ConcTTLSeconds:    600,
	}
	rl, err := NewRedisLimiter("", RequiredPrefix, false, limits)
	if err != nil {
		t.Fatalf("NewRedisLimiter: %v", err)
	}
	ctx := context.Background()
	tid := uuid.New()
	uid := uuid.New()

	p1, err := rl.Acquire(ctx, tid, uid)
	if err != nil {
		t.Fatalf("acquire #1: %v", err)
	}
	p2, err := rl.Acquire(ctx, tid, uid)
	if err != nil {
		t.Fatalf("acquire #2: %v", err)
	}

	// 3rd concurrent request MUST fail concurrency WITHOUT incrementing RPM (remains 2).
	_, err = rl.Acquire(ctx, tid, uid)
	var rej *RejectionError
	if !errors.As(err, &rej) || rej.Reason != "TENANT_CONCURRENCY_EXCEEDED" {
		t.Fatalf("expected TENANT_CONCURRENCY_EXCEEDED, got: %v", err)
	}
	rpm, _ := rl.GetRPM(ctx, tid)
	if rpm != 2 {
		t.Fatalf("two-phase violation: expected RPM=2 after rejected concurrency request, got %d", rpm)
	}

	// Double release must be idempotent and never go below 0.
	_ = p1.Release(ctx)
	_ = p1.Release(ctx)
	conc, _ := rl.GetConcurrency(ctx, tid)
	if conc != 1 {
		t.Fatalf("expected concurrency=1 after idempotent double release of p1, got %d", conc)
	}
	_ = p2.Release(ctx)
	conc, _ = rl.GetConcurrency(ctx, tid)
	if conc != 0 {
		t.Fatalf("expected concurrency=0 after releasing p2, got %d", conc)
	}
}

func TestLiveRedis7TwoPhaseAtomicLuaLimiterAndRelease(t *testing.T) {
	redisURL := strings.TrimSpace(os.Getenv("MODELGATE_REDIS_TEST_URL"))
	requireLive := os.Getenv("EAOP_REQUIRE_LIVE_REDIS") == "1"
	if redisURL == "" {
		if requireLive {
			t.Fatal("EAOP_REQUIRE_LIVE_REDIS=1 is set but MODELGATE_REDIS_TEST_URL is empty")
		}
		t.Skip("MODELGATE_REDIS_TEST_URL not configured; skipping live Redis 7 Lua integration test")
	}

	limits := Limits{
		TenantRPM:         20,
		UserRPM:           20,
		TenantConcurrency: 2,
		UserConcurrency:   2,
		RPMTTLSeconds:     120,
		ConcTTLSeconds:    120,
	}
	rl, err := NewRedisLimiter(redisURL, RequiredPrefix, true, limits)
	if err != nil {
		t.Fatalf("NewRedisLimiter: %v", err)
	}
	defer func() { _ = rl.Close() }()

	ctx := context.Background()
	if err := rl.ProbeHealth(ctx); err != nil {
		t.Fatalf("live Redis 7 health probe failed: %v", err)
	}

	tid := uuid.New()
	uid := uuid.New()

	// 1. Acquire 2 slots.
	p1, err := rl.Acquire(ctx, tid, uid)
	if err != nil {
		t.Fatalf("live Acquire #1: %v", err)
	}
	p2, err := rl.Acquire(ctx, tid, uid)
	if err != nil {
		t.Fatalf("live Acquire #2: %v", err)
	}

	// 2. 3rd concurrent request rejected in Phase 1; RPM MUST stay 2 (zero partial write).
	_, err = rl.Acquire(ctx, tid, uid)
	var rej *RejectionError
	if !errors.As(err, &rej) || rej.Reason != "TENANT_CONCURRENCY_EXCEEDED" {
		t.Fatalf("expected TENANT_CONCURRENCY_EXCEEDED, got: %v", err)
	}
	rpm, err := rl.GetRPM(ctx, tid)
	if err != nil || rpm != 2 {
		t.Fatalf("live Redis two-phase violation: expected RPM=2, got rpm=%d err=%v", rpm, err)
	}

	// 3. Release both slots (including duplicate release) -> concurrency floors cleanly at 0.
	if err := p1.Release(ctx); err != nil {
		t.Fatalf("release p1: %v", err)
	}
	if err := p1.Release(ctx); err != nil {
		t.Fatalf("duplicate release p1: %v", err)
	}
	if err := p2.Release(ctx); err != nil {
		t.Fatalf("release p2: %v", err)
	}
	conc, err := rl.GetConcurrency(ctx, tid)
	if err != nil || conc != 0 {
		t.Fatalf("expected live Redis concurrency=0, got %d (err=%v)", conc, err)
	}

	// 4. High-concurrency race test against live Redis 7 (20 goroutines, cap=4).
	raceLimiter, err := NewRedisLimiter(redisURL, RequiredPrefix, true, Limits{
		TenantRPM:         100,
		UserRPM:           100,
		TenantConcurrency: 4,
		UserConcurrency:   4,
		RPMTTLSeconds:     120,
		ConcTTLSeconds:    120,
	})
	if err != nil {
		t.Fatalf("raceLimiter init: %v", err)
	}
	defer func() { _ = raceLimiter.Close() }()

	raceTenant := uuid.New()
	raceUser := uuid.New()
	var active atomic.Int32
	var maxObserved atomic.Int32
	var succeeded atomic.Int32
	var wg sync.WaitGroup

	for i := 0; i < 20; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			permit, acqErr := raceLimiter.Acquire(ctx, raceTenant, raceUser)
			if acqErr != nil {
				return
			}
			succeeded.Add(1)
			cur := active.Add(1)
			for {
				prev := maxObserved.Load()
				if cur <= prev || maxObserved.CompareAndSwap(prev, cur) {
					break
				}
			}
			time.Sleep(15 * time.Millisecond)
			active.Add(-1)
			_ = permit.Release(ctx)
		}()
	}
	wg.Wait()

	if maxObserved.Load() > 4 {
		t.Fatalf("concurrency cap violated under race: maxObserved=%d > 4", maxObserved.Load())
	}
	if succeeded.Load() == 0 {
		t.Fatal("expected at least some goroutines to acquire slots")
	}
	finalConc, err := raceLimiter.GetConcurrency(ctx, raceTenant)
	if err != nil || finalConc != 0 {
		t.Fatalf("expected final concurrency=0 after race release, got %d (err=%v)", finalConc, err)
	}
}
