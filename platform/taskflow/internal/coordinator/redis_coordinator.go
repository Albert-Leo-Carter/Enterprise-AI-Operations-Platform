package coordinator

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"
	"github.com/redis/go-redis/v9"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/metrics"
)

const RequiredPrefix = "eaop:taskflow:"

var (
	// ErrLeaseAlreadyHeld indicates another active worker holds the run lease.
	ErrLeaseAlreadyHeld = errors.New("run lease is already held by another worker")
	// ErrConcurrencyExceeded indicates tenant or job concurrency limit was exceeded.
	ErrConcurrencyExceeded = errors.New("distributed concurrency limit exceeded")
	// ErrCoordinatorUnavailable indicates Redis is unreachable under Fail-Closed policy (HTTP 503).
	ErrCoordinatorUnavailable = errors.New("redis taskflow coordinator unavailable (fail-closed)")
)

// Lease represents an active distributed execution lease with a monotonic fencing token.
type Lease struct {
	RunID           string
	LockKey         string
	FenceKey        string
	TenantConcKey   string
	JobConcKey      string
	OwnerToken      string
	FencingToken    int64
	TTLSeconds      int
	ConcurrencyKeys []string
}

// Atomic Lua script:
// KEYS[1] = lock_key
// KEYS[2] = fence_key
// KEYS[3] = tenant_conc_key
// KEYS[4] = job_conc_key
// ARGV[1] = owner_token
// ARGV[2] = lease_ttl_seconds
// ARGV[3] = min_fencing_floor
// ARGV[4] = fence_ttl_seconds
// ARGV[5] = max_tenant_concurrency
// ARGV[6] = max_job_concurrency
// ARGV[7] = conc_ttl_seconds
//
// Returns:
//
//	{1, fencing_token} on success
//	{0, "LOCK_HELD"} if lock already exists
//	{0, "TENANT_CONCURRENCY"} if tenant cap exceeded
//	{0, "JOB_CONCURRENCY"} if job cap exceeded
var luaAcquireLease = redis.NewScript(`
if redis.call("exists", KEYS[1]) == 1 then
    return {0, "LOCK_HELD"}
end

local t_cur = tonumber(redis.call("get", KEYS[3]) or "0")
local t_cap = tonumber(ARGV[5])
if t_cur >= t_cap then
    return {0, "TENANT_CONCURRENCY"}
end

local j_cur = tonumber(redis.call("get", KEYS[4]) or "0")
local j_cap = tonumber(ARGV[6])
if j_cur >= j_cap then
    return {0, "JOB_CONCURRENCY"}
end

local ok = redis.call("set", KEYS[1], ARGV[1], "NX", "EX", tonumber(ARGV[2]))
if not ok then
    return {0, "LOCK_HELD"}
end

redis.call("incr", KEYS[3])
redis.call("expire", KEYS[3], tonumber(ARGV[7]))
redis.call("incr", KEYS[4])
redis.call("expire", KEYS[4], tonumber(ARGV[7]))

local cur_fence = tonumber(redis.call("get", KEYS[2]) or "0")
local floor = tonumber(ARGV[3] or "0")
if cur_fence < floor then
    cur_fence = floor
end
local next_fence = cur_fence + 1
redis.call("set", KEYS[2], next_fence, "EX", tonumber(ARGV[4]))

return {1, next_fence}
`)

// Atomic Lua heartbeat renew: only renews TTL if owner_token still matches.
var luaRenewLease = redis.NewScript(`
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("expire", KEYS[1], tonumber(ARGV[2]))
else
    return 0
end
`)

// Atomic Lua release: deletes lock only if owner_token matches, then safely decrements concurrency keys.
var luaReleaseLease = redis.NewScript(`
if redis.call("get", KEYS[1]) ~= ARGV[1] then
    return 0
end
redis.call("del", KEYS[1])
for i = 2, #KEYS do
    local cur = tonumber(redis.call("get", KEYS[i]) or "0")
    if cur <= 1 then
        redis.call("set", KEYS[i], 0, "EX", 60)
    else
        redis.call("decr", KEYS[i])
    end
end
return 1
`)

// Coordinator defines distributed lease and cancel coordination operations.
type Coordinator interface {
	AcquireLease(ctx context.Context, tenantID, jobID, runID uuid.UUID, workerID string, ttlSeconds, maxTenantConc, maxJobConc int, minFencingFloor int64) (Lease, error)
	RenewLease(ctx context.Context, lease Lease) (bool, error)
	ReleaseLease(ctx context.Context, lease Lease) (bool, error)
	SignalCancel(ctx context.Context, runID uuid.UUID, ttl time.Duration) error
	IsCancelSignalled(ctx context.Context, runID uuid.UUID) (bool, error)
	ProbeHealth(ctx context.Context) error
	Close() error
}

// RedisCoordinator implements distributed Lua leases with Fail-Closed default on Redis errors.
type RedisCoordinator struct {
	redisURL       string
	keyPrefix      string
	failClosed     bool
	client         *redis.Client
	mu             sync.Mutex
	memLocks       map[string]memLockEntry
	memFencing     map[string]int64
	memConcurrency map[string]int
	memCancel      map[string]time.Time
}

type memLockEntry struct {
	owner   string
	expires time.Time
}

// NewRedisCoordinator creates a RedisCoordinator enforcing the eaop:taskflow: key prefix.
func NewRedisCoordinator(redisURL, keyPrefix string, failClosed bool) (*RedisCoordinator, error) {
	if keyPrefix == "" {
		keyPrefix = RequiredPrefix
	}
	if !strings.HasSuffix(keyPrefix, ":") {
		keyPrefix += ":"
	}
	if !strings.HasPrefix(keyPrefix, RequiredPrefix) {
		return nil, fmt.Errorf("redis key prefix must start with %q, got %q", RequiredPrefix, keyPrefix)
	}

	c := &RedisCoordinator{
		redisURL:       strings.TrimSpace(redisURL),
		keyPrefix:      keyPrefix,
		failClosed:     failClosed,
		memLocks:       make(map[string]memLockEntry),
		memFencing:     make(map[string]int64),
		memConcurrency: make(map[string]int),
		memCancel:      make(map[string]time.Time),
	}

	if c.redisURL != "" {
		opts, err := redis.ParseURL(c.redisURL)
		if err != nil {
			if failClosed {
				return nil, fmt.Errorf("%w: invalid redis URL: %v", ErrCoordinatorUnavailable, err)
			}
		} else {
			opts.DialTimeout = 1500 * time.Millisecond
			opts.ReadTimeout = 1500 * time.Millisecond
			opts.WriteTimeout = 1500 * time.Millisecond
			opts.MaxRetries = 1
			c.client = redis.NewClient(opts)
		}
	}

	return c, nil
}

// MakeKey constructs a prefixed Redis key and enforces the eaop:taskflow: namespace.
func (c *RedisCoordinator) MakeKey(kind, suffix string) (string, error) {
	key := fmt.Sprintf("%s%s:%s", c.keyPrefix, kind, suffix)
	if !strings.HasPrefix(key, RequiredPrefix) {
		return "", fmt.Errorf("invalid redis key %q: must start with %q", key, RequiredPrefix)
	}
	return key, nil
}

// ProbeHealth verifies Redis connectivity via PING.
func (c *RedisCoordinator) ProbeHealth(ctx context.Context) error {
	if c.client == nil {
		if c.redisURL != "" && c.failClosed {
			return ErrCoordinatorUnavailable
		}
		return nil
	}
	if err := c.client.Ping(ctx).Err(); err != nil {
		return fmt.Errorf("%w: %v", ErrCoordinatorUnavailable, err)
	}
	return nil
}

// AcquireLease atomically acquires a distributed run lease and monotonic fencing token.
func (c *RedisCoordinator) AcquireLease(
	ctx context.Context,
	tenantID, jobID, runID uuid.UUID,
	workerID string,
	ttlSeconds, maxTenantConc, maxJobConc int,
	minFencingFloor int64,
) (Lease, error) {
	if ttlSeconds < 5 {
		ttlSeconds = 5
	}
	if maxTenantConc < 1 {
		maxTenantConc = 20
	}
	if maxJobConc < 1 {
		maxJobConc = 5
	}
	if minFencingFloor < 0 {
		minFencingFloor = 0
	}

	ownerToken := fmt.Sprintf("%s:%s", workerID, uuid.NewString()[:12])
	lockKey, err := c.MakeKey("lock", runID.String())
	if err != nil {
		return Lease{}, err
	}
	fenceKey, err := c.MakeKey("fence", runID.String())
	if err != nil {
		return Lease{}, err
	}
	tConcKey, err := c.MakeKey("conc:tenant", tenantID.String())
	if err != nil {
		return Lease{}, err
	}
	jConcKey, err := c.MakeKey("conc:job", fmt.Sprintf("%s:%s", tenantID.String(), jobID.String()))
	if err != nil {
		return Lease{}, err
	}

	concTTL := ttlSeconds * 3
	if concTTL < 300 {
		concTTL = 300
	}
	fenceTTL := 86400 * 7

	if c.client != nil {
		res, err := luaAcquireLease.Run(
			ctx,
			c.client,
			[]string{lockKey, fenceKey, tConcKey, jConcKey},
			ownerToken,
			ttlSeconds,
			minFencingFloor,
			fenceTTL,
			maxTenantConc,
			maxJobConc,
			concTTL,
		).Slice()
		if err != nil {
			metrics.LeaseErrorsTotal.WithLabelValues("acquire_redis_error").Inc()
			if c.failClosed {
				return Lease{}, fmt.Errorf("%w: %v", ErrCoordinatorUnavailable, err)
			}
		} else if len(res) == 2 {
			code, _ := res[0].(int64)
			if code == 1 {
				fence, _ := res[1].(int64)
				return Lease{
					RunID:           runID.String(),
					LockKey:         lockKey,
					FenceKey:        fenceKey,
					TenantConcKey:   tConcKey,
					JobConcKey:      jConcKey,
					OwnerToken:      ownerToken,
					FencingToken:    fence,
					TTLSeconds:      ttlSeconds,
					ConcurrencyKeys: []string{tConcKey, jConcKey},
				}, nil
			}
			reason, _ := res[1].(string)
			switch reason {
			case "LOCK_HELD":
				return Lease{}, ErrLeaseAlreadyHeld
			case "TENANT_CONCURRENCY", "JOB_CONCURRENCY":
				return Lease{}, fmt.Errorf("%w: %s", ErrConcurrencyExceeded, reason)
			default:
				return Lease{}, ErrLeaseAlreadyHeld
			}
		}
	} else if c.redisURL != "" && c.failClosed {
		return Lease{}, ErrCoordinatorUnavailable
	}

	// In-memory fallback (only when REDIS_URL is empty or FailClosed is explicitly disabled).
	c.mu.Lock()
	defer c.mu.Unlock()

	now := time.Now()
	if existing, ok := c.memLocks[lockKey]; ok && existing.expires.After(now) {
		return Lease{}, ErrLeaseAlreadyHeld
	}
	if c.memConcurrency[tConcKey] >= maxTenantConc {
		return Lease{}, fmt.Errorf("%w: TENANT_CONCURRENCY", ErrConcurrencyExceeded)
	}
	if c.memConcurrency[jConcKey] >= maxJobConc {
		return Lease{}, fmt.Errorf("%w: JOB_CONCURRENCY", ErrConcurrencyExceeded)
	}

	c.memLocks[lockKey] = memLockEntry{
		owner:   ownerToken,
		expires: now.Add(time.Duration(ttlSeconds) * time.Second),
	}
	c.memConcurrency[tConcKey]++
	c.memConcurrency[jConcKey]++

	curFence := c.memFencing[fenceKey]
	if curFence < minFencingFloor {
		curFence = minFencingFloor
	}
	nextFence := curFence + 1
	c.memFencing[fenceKey] = nextFence

	return Lease{
		RunID:           runID.String(),
		LockKey:         lockKey,
		FenceKey:        fenceKey,
		TenantConcKey:   tConcKey,
		JobConcKey:      jConcKey,
		OwnerToken:      ownerToken,
		FencingToken:    nextFence,
		TTLSeconds:      ttlSeconds,
		ConcurrencyKeys: []string{tConcKey, jConcKey},
	}, nil
}

// RenewLease atomically extends lease TTL only if owner_token still matches.
func (c *RedisCoordinator) RenewLease(ctx context.Context, lease Lease) (bool, error) {
	if c.client != nil {
		n, err := luaRenewLease.Run(ctx, c.client, []string{lease.LockKey}, lease.OwnerToken, lease.TTLSeconds).Int64()
		if err != nil {
			metrics.LeaseErrorsTotal.WithLabelValues("renew_redis_error").Inc()
			if c.failClosed {
				return false, fmt.Errorf("%w: %v", ErrCoordinatorUnavailable, err)
			}
		} else {
			return n == 1, nil
		}
	} else if c.redisURL != "" && c.failClosed {
		return false, ErrCoordinatorUnavailable
	}

	c.mu.Lock()
	defer c.mu.Unlock()
	existing, ok := c.memLocks[lease.LockKey]
	if ok && existing.owner == lease.OwnerToken && existing.expires.After(time.Now()) {
		c.memLocks[lease.LockKey] = memLockEntry{
			owner:   lease.OwnerToken,
			expires: time.Now().Add(time.Duration(lease.TTLSeconds) * time.Second),
		}
		return true, nil
	}
	return false, nil
}

// ReleaseLease atomically releases lock and decrements concurrency counters if owner_token matches.
func (c *RedisCoordinator) ReleaseLease(ctx context.Context, lease Lease) (bool, error) {
	keys := make([]string, 0, 1+len(lease.ConcurrencyKeys))
	keys = append(keys, lease.LockKey)
	keys = append(keys, lease.ConcurrencyKeys...)

	if c.client != nil {
		n, err := luaReleaseLease.Run(ctx, c.client, keys, lease.OwnerToken).Int64()
		if err != nil {
			metrics.LeaseErrorsTotal.WithLabelValues("release_redis_error").Inc()
			if c.failClosed {
				return false, fmt.Errorf("%w: %v", ErrCoordinatorUnavailable, err)
			}
		} else {
			return n == 1, nil
		}
	} else if c.redisURL != "" && c.failClosed {
		return false, ErrCoordinatorUnavailable
	}

	c.mu.Lock()
	defer c.mu.Unlock()
	existing, ok := c.memLocks[lease.LockKey]
	if ok && existing.owner == lease.OwnerToken {
		delete(c.memLocks, lease.LockKey)
		for _, ck := range lease.ConcurrencyKeys {
			if c.memConcurrency[ck] > 0 {
				c.memConcurrency[ck]--
			}
		}
		return true, nil
	}
	return false, nil
}

// SignalCancel sets a bounded cancellation marker for a run.
func (c *RedisCoordinator) SignalCancel(ctx context.Context, runID uuid.UUID, ttl time.Duration) error {
	if ttl <= 0 {
		ttl = time.Hour
	}
	key, err := c.MakeKey("cancel", runID.String())
	if err != nil {
		return err
	}
	if c.client != nil {
		if err := c.client.Set(ctx, key, "1", ttl).Err(); err != nil {
			if c.failClosed {
				return fmt.Errorf("%w: %v", ErrCoordinatorUnavailable, err)
			}
		} else {
			return nil
		}
	} else if c.redisURL != "" && c.failClosed {
		return ErrCoordinatorUnavailable
	}

	c.mu.Lock()
	c.memCancel[key] = time.Now().Add(ttl)
	c.mu.Unlock()
	return nil
}

// IsCancelSignalled checks if cancellation has been requested for a run.
func (c *RedisCoordinator) IsCancelSignalled(ctx context.Context, runID uuid.UUID) (bool, error) {
	key, err := c.MakeKey("cancel", runID.String())
	if err != nil {
		return false, err
	}
	if c.client != nil {
		n, err := c.client.Exists(ctx, key).Result()
		if err != nil {
			if c.failClosed {
				return false, fmt.Errorf("%w: %v", ErrCoordinatorUnavailable, err)
			}
		} else {
			return n > 0, nil
		}
	} else if c.redisURL != "" && c.failClosed {
		return false, ErrCoordinatorUnavailable
	}

	c.mu.Lock()
	exp, ok := c.memCancel[key]
	c.mu.Unlock()
	return ok && exp.After(time.Now()), nil
}

// Close closes the underlying Redis client if initialized.
func (c *RedisCoordinator) Close() error {
	if c.client != nil {
		return c.client.Close()
	}
	return nil
}
