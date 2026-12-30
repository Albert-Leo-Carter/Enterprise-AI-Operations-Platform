package coordinator

import (
	"context"
	"errors"
	"os"
	"strings"
	"testing"

	"github.com/google/uuid"
)

func TestPrefixEnforcement(t *testing.T) {
	if _, err := NewRedisCoordinator("", "eaop:other:", true); err == nil {
		t.Fatal("expected error when key prefix does not start with eaop:taskflow:")
	}
	c, err := NewRedisCoordinator("", "eaop:taskflow:", true)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	k, err := c.MakeKey("lock", "run-1")
	if err != nil || !strings.HasPrefix(k, RequiredPrefix) {
		t.Fatalf("unexpected key %q (err=%v)", k, err)
	}
}

func TestRedisFailClosedWhenUnreachable(t *testing.T) {
	// Port 1 is closed; Fail-Closed MUST return ErrCoordinatorUnavailable (HTTP 503).
	c, err := NewRedisCoordinator("redis://127.0.0.1:1/0", "eaop:taskflow:", true)
	if err != nil {
		t.Fatalf("unexpected constructor error: %v", err)
	}
	defer func() { _ = c.Close() }()

	ctx := context.Background()
	if err := c.ProbeHealth(ctx); !errors.Is(err, ErrCoordinatorUnavailable) {
		t.Fatalf("expected ErrCoordinatorUnavailable from ProbeHealth, got: %v", err)
	}

	_, err = c.AcquireLease(ctx, uuid.New(), uuid.New(), uuid.New(), "w1", 15, 10, 5, 0)
	if !errors.Is(err, ErrCoordinatorUnavailable) {
		t.Fatalf("expected ErrCoordinatorUnavailable from AcquireLease, got: %v", err)
	}
}

func TestLiveRedis7LuaLeaseFencingAndHeartbeat(t *testing.T) {
	redisURL := strings.TrimSpace(os.Getenv("TASKFLOW_REDIS_TEST_URL"))
	requireLive := os.Getenv("EAOP_REQUIRE_LIVE_PG16") == "1"
	if redisURL == "" {
		if requireLive {
			t.Fatal("EAOP_REQUIRE_LIVE_PG16=1 is set but TASKFLOW_REDIS_TEST_URL is empty")
		}
		t.Skip("TASKFLOW_REDIS_TEST_URL not configured; skipping live Redis 7 test")
	}

	c, err := NewRedisCoordinator(redisURL, "eaop:taskflow:", true)
	if err != nil {
		t.Fatalf("init RedisCoordinator: %v", err)
	}
	defer func() { _ = c.Close() }()

	ctx := context.Background()
	if err := c.ProbeHealth(ctx); err != nil {
		t.Fatalf("live Redis 7 health probe failed: %v", err)
	}

	tenantID := uuid.New()
	jobID := uuid.New()
	runID := uuid.New()

	// 1. Acquire lease with minFencingFloor=10 -> token must be 11.
	lease1, err := c.AcquireLease(ctx, tenantID, jobID, runID, "worker-a", 15, 5, 2, 10)
	if err != nil {
		t.Fatalf("AcquireLease #1 failed: %v", err)
	}
	if lease1.FencingToken != 11 {
		t.Fatalf("expected fencing token 11, got %d", lease1.FencingToken)
	}

	// 2. Second concurrent worker must fail with ErrLeaseAlreadyHeld.
	if _, err := c.AcquireLease(ctx, tenantID, jobID, runID, "worker-b", 15, 5, 2, 0); !errors.Is(err, ErrLeaseAlreadyHeld) {
		t.Fatalf("expected ErrLeaseAlreadyHeld, got: %v", err)
	}

	// 3. Heartbeat renew succeeds for legitimate owner, fails for wrong owner.
	ok, err := c.RenewLease(ctx, lease1)
	if err != nil || !ok {
		t.Fatalf("expected RenewLease=true, got ok=%v err=%v", ok, err)
	}
	wrongLease := lease1
	wrongLease.OwnerToken = "worker-imposter:deadbeef"
	okWrong, err := c.RenewLease(ctx, wrongLease)
	if err != nil || okWrong {
		t.Fatalf("expected wrong owner RenewLease=false, got ok=%v err=%v", okWrong, err)
	}

	// 4. Release with wrong owner fails; release with legitimate owner succeeds.
	if relWrong, err := c.ReleaseLease(ctx, wrongLease); err != nil || relWrong {
		t.Fatalf("expected wrong owner ReleaseLease=false, got %v (err=%v)", relWrong, err)
	}
	if relOK, err := c.ReleaseLease(ctx, lease1); err != nil || !relOK {
		t.Fatalf("expected legitimate owner ReleaseLease=true, got %v (err=%v)", relOK, err)
	}

	// 5. Re-acquiring lease must yield monotonically increasing fencing token (12).
	lease2, err := c.AcquireLease(ctx, tenantID, jobID, runID, "worker-b", 15, 5, 2, 0)
	if err != nil {
		t.Fatalf("AcquireLease #2 failed: %v", err)
	}
	defer func() { _, _ = c.ReleaseLease(ctx, lease2) }()
	if lease2.FencingToken <= lease1.FencingToken {
		t.Fatalf("expected monotonic fencing token > %d, got %d", lease1.FencingToken, lease2.FencingToken)
	}
}
