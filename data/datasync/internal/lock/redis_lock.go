package lock

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"
	"github.com/redis/go-redis/v9"
)

var (
	// ErrLockHeld indicates another concurrent sync run already holds the pipeline lock (409).
	ErrLockHeld = errors.New("pipeline distributed lock is already held")
	// ErrLockUnavailable indicates Redis is unreachable or errored under Fail-Closed policy (503).
	ErrLockUnavailable = errors.New("distributed lock backend unavailable (fail-closed)")
)

// Lease represents an acquired distributed lock token.
type Lease struct {
	Key   string
	Token string
}

// Locker defines atomic distributed lock operations for preventing duplicate pipeline runs.
type Locker interface {
	Acquire(ctx context.Context, resourceKey string, ttl time.Duration) (*Lease, error)
	Release(ctx context.Context, lease *Lease) error
	Ping(ctx context.Context) error
	Close() error
}

// Lua scripts for atomic compare-and-delete (only owner with matching token may release).
var releaseLuaScript = redis.NewScript(`
if redis.call("GET", KEYS[1]) == ARGV[1] then
    return redis.call("DEL", KEYS[1])
else
    return 0
end
`)

// RedisLocker implements Locker backed by Redis 7 with mandatory "eaop:datasync:" key prefix
// and Fail-Closed semantics.
type RedisLocker struct {
	client     *redis.Client
	prefix     string
	failClosed bool
}

// NewRedisLocker creates a Redis 7 distributed locker from a Redis URL.
func NewRedisLocker(redisURL, prefix string, failClosed bool) (*RedisLocker, error) {
	if !strings.HasPrefix(prefix, "eaop:datasync:") {
		return nil, fmt.Errorf("redis prefix must start with 'eaop:datasync:', got %q", prefix)
	}
	opts, err := redis.ParseURL(redisURL)
	if err != nil {
		return nil, fmt.Errorf("parse REDIS_URL: %w", err)
	}
	if opts.DialTimeout == 0 {
		opts.DialTimeout = 3 * time.Second
	}
	if opts.ReadTimeout == 0 {
		opts.ReadTimeout = 3 * time.Second
	}
	if opts.WriteTimeout == 0 {
		opts.WriteTimeout = 3 * time.Second
	}
	client := redis.NewClient(opts)
	return &RedisLocker{
		client:     client,
		prefix:     prefix,
		failClosed: failClosed,
	}, nil
}

// NewRedisLockerFromClient wraps an existing *redis.Client (useful for tests).
func NewRedisLockerFromClient(client *redis.Client, prefix string, failClosed bool) (*RedisLocker, error) {
	if !strings.HasPrefix(prefix, "eaop:datasync:") {
		return nil, fmt.Errorf("redis prefix must start with 'eaop:datasync:', got %q", prefix)
	}
	return &RedisLocker{
		client:     client,
		prefix:     prefix,
		failClosed: failClosed,
	}, nil
}

func (l *RedisLocker) fullKey(resourceKey string) string {
	clean := strings.TrimPrefix(resourceKey, l.prefix)
	return l.prefix + clean
}

// Acquire atomically acquires a lock with SET NX PX. Under Fail-Closed, any Redis error returns ErrLockUnavailable.
func (l *RedisLocker) Acquire(ctx context.Context, resourceKey string, ttl time.Duration) (*Lease, error) {
	if ttl <= 0 {
		ttl = 60 * time.Second
	}
	key := l.fullKey(resourceKey)
	token := uuid.NewString()

	ok, err := l.client.SetNX(ctx, key, token, ttl).Result()
	if err != nil {
		if l.failClosed {
			return nil, fmt.Errorf("%w: %v", ErrLockUnavailable, err)
		}
		return &Lease{Key: key, Token: token}, nil
	}
	if !ok {
		return nil, ErrLockHeld
	}
	return &Lease{Key: key, Token: token}, nil
}

// Release atomically deletes the lock key only if its value still matches lease.Token via Lua script.
func (l *RedisLocker) Release(ctx context.Context, lease *Lease) error {
	if lease == nil {
		return nil
	}
	_, err := releaseLuaScript.Run(ctx, l.client, []string{lease.Key}, lease.Token).Result()
	if err != nil && !errors.Is(err, redis.Nil) {
		if l.failClosed {
			return fmt.Errorf("%w: release failed: %v", ErrLockUnavailable, err)
		}
	}
	return nil
}

// Ping verifies Redis 7 liveness for /health/ready.
func (l *RedisLocker) Ping(ctx context.Context) error {
	if err := l.client.Ping(ctx).Err(); err != nil {
		return fmt.Errorf("%w: %v", ErrLockUnavailable, err)
	}
	return nil
}

// Close closes the underlying Redis client.
func (l *RedisLocker) Close() error {
	return l.client.Close()
}

// MemoryLocker is an in-process Locker for deterministic unit tests (never used when REDIS_URL is set).
type MemoryLocker struct {
	mu      sync.Mutex
	prefix  string
	entries map[string]memEntry
	failErr error
}

type memEntry struct {
	token     string
	expiresAt time.Time
}

// NewMemoryLocker creates an in-memory locker with mandatory eaop:datasync: prefix.
func NewMemoryLocker() *MemoryLocker {
	return &MemoryLocker{
		prefix:  "eaop:datasync:",
		entries: make(map[string]memEntry),
	}
}

// SetFailError forces Fail-Closed 503 behavior in unit tests.
func (m *MemoryLocker) SetFailError(err error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.failErr = err
}

func (m *MemoryLocker) Acquire(_ context.Context, resourceKey string, ttl time.Duration) (*Lease, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.failErr != nil {
		return nil, fmt.Errorf("%w: %v", ErrLockUnavailable, m.failErr)
	}
	if ttl <= 0 {
		ttl = 60 * time.Second
	}
	key := m.prefix + strings.TrimPrefix(resourceKey, m.prefix)
	now := time.Now()
	if e, exists := m.entries[key]; exists && now.Before(e.expiresAt) {
		return nil, ErrLockHeld
	}
	token := uuid.NewString()
	m.entries[key] = memEntry{token: token, expiresAt: now.Add(ttl)}
	return &Lease{Key: key, Token: token}, nil
}

func (m *MemoryLocker) Release(_ context.Context, lease *Lease) error {
	if lease == nil {
		return nil
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	if e, exists := m.entries[lease.Key]; exists && e.token == lease.Token {
		delete(m.entries, lease.Key)
	}
	return nil
}

func (m *MemoryLocker) Ping(_ context.Context) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.failErr != nil {
		return fmt.Errorf("%w: %v", ErrLockUnavailable, m.failErr)
	}
	return nil
}

func (m *MemoryLocker) Close() error { return nil }
