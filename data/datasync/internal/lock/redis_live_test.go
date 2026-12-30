package lock

import (
	"context"
	"errors"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
)

func TestLiveRedis7AtomicLuaLockAndFailClosed(t *testing.T) {
	requireLive := os.Getenv("EAOP_REQUIRE_LIVE_PG16") == "1"
	redisURL := os.Getenv("DATASYNC_REDIS7_TEST_URL")
	if redisURL == "" {
		if requireLive {
			t.Fatal("EAOP_REQUIRE_LIVE_PG16=1 is set, but DATASYNC_REDIS7_TEST_URL is empty")
		}
		t.Skip("skipping live Redis 7 test (DATASYNC_REDIS7_TEST_URL not set)")
	}

	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()

	locker, err := NewRedisLocker(redisURL, "eaop:datasync:", true)
	if err != nil {
		t.Fatalf("create redis locker: %v", err)
	}
	defer func() { _ = locker.Close() }()

	if err := locker.Ping(ctx); err != nil {
		t.Fatalf("redis ping failed: %v", err)
	}

	resource := "lock:pipeline:ci-test:" + uuid.NewString()
	lease, err := locker.Acquire(ctx, resource, 30*time.Second)
	if err != nil {
		t.Fatalf("acquire lock: %v", err)
	}
	if !strings.HasPrefix(lease.Key, "eaop:datasync:") {
		t.Fatalf("expected eaop:datasync: key prefix, got %q", lease.Key)
	}

	// Second concurrent acquire MUST return ErrLockHeld.
	if _, err := locker.Acquire(ctx, resource, 30*time.Second); !errors.Is(err, ErrLockHeld) {
		t.Fatalf("expected ErrLockHeld on duplicate acquire, got %v", err)
	}

	// Attempting to release with a wrong token MUST NOT unlock the resource (Lua compare-and-delete).
	if err := locker.Release(ctx, &Lease{Key: lease.Key, Token: "wrong-token"}); err != nil {
		t.Fatalf("release with wrong token errored unexpectedly: %v", err)
	}
	if _, err := locker.Acquire(ctx, resource, 30*time.Second); !errors.Is(err, ErrLockHeld) {
		t.Fatalf("expected lock to remain held after wrong-token release, got %v", err)
	}

	// Releasing with the valid token unlocks cleanly.
	if err := locker.Release(ctx, lease); err != nil {
		t.Fatalf("release with valid token failed: %v", err)
	}
	lease2, err := locker.Acquire(ctx, resource, 10*time.Second)
	if err != nil {
		t.Fatalf("re-acquire after release failed: %v", err)
	}
	_ = locker.Release(ctx, lease2)

	// Fail-Closed check against unreachable Redis port -> MUST return ErrLockUnavailable.
	badLocker, err := NewRedisLocker("redis://127.0.0.1:1/0", "eaop:datasync:", true)
	if err != nil {
		t.Fatalf("create bad redis locker: %v", err)
	}
	defer func() { _ = badLocker.Close() }()

	if _, err := badLocker.Acquire(ctx, "lock:failclosed:test", 10*time.Second); !errors.Is(err, ErrLockUnavailable) {
		t.Fatalf("expected ErrLockUnavailable (Fail-Closed 503) on unreachable Redis, got %v", err)
	}
}
