package limiter

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"
	"github.com/redis/go-redis/v9"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/ai/modelgate-proxy/internal/metrics"
)

const RequiredPrefix = "eaop:modelgate:"

var (
	// ErrRateLimited indicates RPM or concurrency limit was exceeded (HTTP 429).
	ErrRateLimited = errors.New("rate limit or concurrency slot exceeded")
	// ErrLimiterUnavailable indicates Redis is unreachable under Fail-Closed policy (HTTP 503).
	ErrLimiterUnavailable = errors.New("redis modelgate limiter unavailable (fail-closed)")
)

// Limits defines per-tenant and per-user RPM and concurrency caps.
type Limits struct {
	TenantRPM         int
	UserRPM           int
	TenantConcurrency int
	UserConcurrency   int
	RPMTTLSeconds     int
	ConcTTLSeconds    int
}

// DefaultLimits returns conservative EAOP ModelGate defaults.
func DefaultLimits() Limits {
	return Limits{
		TenantRPM:         600,
		UserRPM:           120,
		TenantConcurrency: 64,
		UserConcurrency:   16,
		RPMTTLSeconds:     120,
		ConcTTLSeconds:    600,
	}
}

// RejectionError provides structured reason metadata when a request is throttled.
type RejectionError struct {
	Reason  string
	Current int64
	Limit   int
}

func (e *RejectionError) Error() string {
	return fmt.Sprintf("%s: %s (current=%d, limit=%d)", ErrRateLimited.Error(), e.Reason, e.Current, e.Limit)
}

func (e *RejectionError) Unwrap() error {
	return ErrRateLimited
}

// SlotPermit represents an acquired concurrency slot that MUST be released when the request/SSE stream ends.
type SlotPermit struct {
	TenantConcKey string
	UserConcKey   string
	TenantRPM     int64
	TenantConc    int64
	releaseFn     func(ctx context.Context) error
	once          sync.Once
}

// Release atomically releases the held concurrency slot (idempotent via sync.Once).
func (p *SlotPermit) Release(ctx context.Context) error {
	if p == nil || p.releaseFn == nil {
		return nil
	}
	var releaseErr error
	p.once.Do(func() {
		releaseErr = p.releaseFn(ctx)
	})
	return releaseErr
}

// Two-phase atomic Lua script (Check ALL before Write ALL):
// KEYS[1] = eaop:modelgate:rpm:tenant:<tid>:<minute>
// KEYS[2] = eaop:modelgate:rpm:user:<tid>:<uid>:<minute>
// KEYS[3] = eaop:modelgate:conc:tenant:<tid>
// KEYS[4] = eaop:modelgate:conc:user:<tid>:<uid>
// ARGV[1] = tenant_rpm_limit
// ARGV[2] = user_rpm_limit
// ARGV[3] = tenant_conc_limit
// ARGV[4] = user_conc_limit
// ARGV[5] = rpm_ttl_seconds
// ARGV[6] = conc_ttl_seconds
//
// Returns:
//
//	{1, "OK", new_tenant_rpm, new_tenant_conc} on success
//	{0, "<REASON>", offending_current, offending_limit} on rejection (zero mutations performed)
var luaAcquireSlot = redis.NewScript(`
local t_rpm = tonumber(redis.call("get", KEYS[1]) or "0")
local u_rpm = tonumber(redis.call("get", KEYS[2]) or "0")
local t_conc = tonumber(redis.call("get", KEYS[3]) or "0")
local u_conc = tonumber(redis.call("get", KEYS[4]) or "0")

local t_rpm_cap = tonumber(ARGV[1])
local u_rpm_cap = tonumber(ARGV[2])
local t_conc_cap = tonumber(ARGV[3])
local u_conc_cap = tonumber(ARGV[4])
local rpm_ttl = tonumber(ARGV[5])
local conc_ttl = tonumber(ARGV[6])

-- Phase 1: Check ALL constraints before writing ANY key.
if t_rpm >= t_rpm_cap then
    return {0, "TENANT_RPM_EXCEEDED", t_rpm, t_rpm_cap}
end
if u_rpm >= u_rpm_cap then
    return {0, "USER_RPM_EXCEEDED", u_rpm, u_rpm_cap}
end
if t_conc >= t_conc_cap then
    return {0, "TENANT_CONCURRENCY_EXCEEDED", t_conc, t_conc_cap}
end
if u_conc >= u_conc_cap then
    return {0, "USER_CONCURRENCY_EXCEEDED", u_conc, u_conc_cap}
end

-- Phase 2: All checks passed; mutate ALL counters atomically.
local new_t_rpm = redis.call("incr", KEYS[1])
redis.call("expire", KEYS[1], rpm_ttl)

redis.call("incr", KEYS[2])
redis.call("expire", KEYS[2], rpm_ttl)

local new_t_conc = redis.call("incr", KEYS[3])
redis.call("expire", KEYS[3], conc_ttl)

redis.call("incr", KEYS[4])
redis.call("expire", KEYS[4], conc_ttl)

return {1, "OK", new_t_rpm, new_t_conc}
`)

// Atomic Lua release script: decrements concurrency keys with floor at 0 (never negative).
// KEYS[1] = tenant_conc_key
// KEYS[2] = user_conc_key
// ARGV[1] = conc_ttl_seconds
var luaReleaseSlot = redis.NewScript(`
local ttl = tonumber(ARGV[1])
for i = 1, #KEYS do
    local cur = tonumber(redis.call("get", KEYS[i]) or "0")
    if cur <= 1 then
        redis.call("set", KEYS[i], 0, "EX", ttl)
    else
        redis.call("decr", KEYS[i])
        redis.call("expire", KEYS[i], ttl)
    end
end
return 1
`)

// Limiter defines the rate-limiting and concurrency slot control interface.
type Limiter interface {
	Acquire(ctx context.Context, tenantID, userID uuid.UUID) (*SlotPermit, error)
	ProbeHealth(ctx context.Context) error
	Close() error
}

// RedisLimiter implements two-phase atomic Redis 7 Lua rate limiting and concurrency control.
type RedisLimiter struct {
	redisURL   string
	keyPrefix  string
	failClosed bool
	limits     Limits
	client     *redis.Client
	nowFunc    func() time.Time

	mu      sync.Mutex
	memRPM  map[string]int64
	memConc map[string]int64
}

// NewRedisLimiter creates a RedisLimiter enforcing the eaop:modelgate: key prefix and Fail-Closed default.
func NewRedisLimiter(redisURL, keyPrefix string, failClosed bool, limits Limits) (*RedisLimiter, error) {
	if keyPrefix == "" {
		keyPrefix = RequiredPrefix
	}
	if !strings.HasSuffix(keyPrefix, ":") {
		keyPrefix += ":"
	}
	if !strings.HasPrefix(keyPrefix, RequiredPrefix) {
		return nil, fmt.Errorf("redis key prefix must start with %q, got %q", RequiredPrefix, keyPrefix)
	}
	if limits.TenantRPM <= 0 {
		limits.TenantRPM = 600
	}
	if limits.UserRPM <= 0 {
		limits.UserRPM = 120
	}
	if limits.TenantConcurrency <= 0 {
		limits.TenantConcurrency = 64
	}
	if limits.UserConcurrency <= 0 {
		limits.UserConcurrency = 16
	}
	if limits.RPMTTLSeconds <= 0 {
		limits.RPMTTLSeconds = 120
	}
	if limits.ConcTTLSeconds <= 0 {
		limits.ConcTTLSeconds = 600
	}

	rl := &RedisLimiter{
		redisURL:   strings.TrimSpace(redisURL),
		keyPrefix:  keyPrefix,
		failClosed: failClosed,
		limits:     limits,
		nowFunc:    time.Now,
		memRPM:     make(map[string]int64),
		memConc:    make(map[string]int64),
	}

	if rl.redisURL != "" {
		opts, err := redis.ParseURL(rl.redisURL)
		if err != nil {
			if failClosed {
				return nil, fmt.Errorf("%w: invalid redis URL: %v", ErrLimiterUnavailable, err)
			}
		} else {
			opts.DialTimeout = 1500 * time.Millisecond
			opts.ReadTimeout = 1500 * time.Millisecond
			opts.WriteTimeout = 1500 * time.Millisecond
			opts.MaxRetries = 1
			rl.client = redis.NewClient(opts)
		}
	}

	return rl, nil
}

// MakeKey constructs a namespaced key guaranteed to carry the eaop:modelgate: prefix.
func (rl *RedisLimiter) MakeKey(kind, suffix string) (string, error) {
	key := fmt.Sprintf("%s%s:%s", rl.keyPrefix, kind, suffix)
	if !strings.HasPrefix(key, RequiredPrefix) {
		return nil, fmt.Errorf("invalid redis key %q: must start with %q", key, RequiredPrefix)
	}
	return key, nil
}

// Acquire performs the two-phase atomic check-all-then-write-all RPM + concurrency acquisition.
func (rl *RedisLimiter) Acquire(ctx context.Context, tenantID, userID uuid.UUID) (*SlotPermit, error) {
	minuteBucket := rl.nowFunc().UTC().Format("200601021504")
	tRPMKey, err := rl.MakeKey("rpm:tenant", fmt.Sprintf("%s:%s", tenantID.String(), minuteBucket))
	if err != nil {
		return nil, err
	}
	uRPMKey, err := rl.MakeKey("rpm:user", fmt.Sprintf("%s:%s:%s", tenantID.String(), userID.String(), minuteBucket))
	if err != nil {
		return nil, err
	}
	tConcKey, err := rl.MakeKey("conc:tenant", tenantID.String())
	if err != nil {
		return nil, err
	}
	uConcKey, err := rl.MakeKey("conc:user", fmt.Sprintf("%s:%s", tenantID.String(), userID.String()))
	if err != nil {
		return nil, err
	}

	if rl.client == nil {
		if rl.failClosed {
			metrics.RedisErrorsTotal.WithLabelValues("acquire").Inc()
			return nil, fmt.Errorf("%w: redis client not configured", ErrLimiterUnavailable)
		}
		return rl.acquireInMemory(tRPMKey, uRPMKey, tConcKey, uConcKey)
	}

	rawRes, err := luaAcquireSlot.Run(
		ctx,
		rl.client,
		[]string{tRPMKey, uRPMKey, tConcKey, uConcKey},
		rl.limits.TenantRPM,
		rl.limits.UserRPM,
		rl.limits.TenantConcurrency,
		rl.limits.UserConcurrency,
		rl.limits.RPMTTLSeconds,
		rl.limits.ConcTTLSeconds,
	).Result()
	if err != nil {
		metrics.RedisErrorsTotal.WithLabelValues("acquire").Inc()
		if rl.failClosed {
			return nil, fmt.Errorf("%w: %v", ErrLimiterUnavailable, err)
		}
		return rl.acquireInMemory(tRPMKey, uRPMKey, tConcKey, uConcKey)
	}

	arr, ok := rawRes.([]any)
	if !ok || len(arr) < 4 {
		metrics.RedisErrorsTotal.WithLabelValues("acquire_parse").Inc()
		return nil, fmt.Errorf("%w: unexpected lua reply %T", ErrLimiterUnavailable, rawRes)
	}

	allowed := toInt64(arr[0])
	reason := fmt.Sprintf("%v", arr[1])
	v1 := toInt64(arr[2])
	v2 := toInt64(arr[3])

	if allowed == 0 {
		metrics.RateLimitRejectedTotal.WithLabelValues(reason).Inc()
		return nil, &RejectionError{
			Reason:  reason,
			Current: v1,
			Limit:   int(v2),
		}
	}

	permit := &SlotPermit{
		TenantConcKey: tConcKey,
		UserConcKey:   uConcKey,
		TenantRPM:     v1,
		TenantConc:    v2,
	}
	permit.releaseFn = func(releaseCtx context.Context) error {
		return rl.releaseRedis(releaseCtx, tConcKey, uConcKey)
	}
	return permit, nil
}

func (rl *RedisLimiter) releaseRedis(ctx context.Context, tConcKey, uConcKey string) error {
	if rl.client == nil {
		return nil
	}
	if ctx == nil || ctx.Err() != nil {
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(context.Background(), 2*time.Second)
		defer cancel()
	}
	if _, err := luaReleaseSlot.Run(ctx, rl.client, []string{tConcKey, uConcKey}, rl.limits.ConcTTLSeconds).Result(); err != nil {
		metrics.RedisErrorsTotal.WithLabelValues("release").Inc()
		return err
	}
	return nil
}

// GetConcurrency returns the current concurrency count for a tenant (helpful for verification/tests).
func (rl *RedisLimiter) GetConcurrency(ctx context.Context, tenantID uuid.UUID) (int64, error) {
	tConcKey, err := rl.MakeKey("conc:tenant", tenantID.String())
	if err != nil {
		return 0, err
	}
	if rl.client == nil {
		rl.mu.Lock()
		defer rl.mu.Unlock()
		return rl.memConc[tConcKey], nil
	}
	val, err := rl.client.Get(ctx, tConcKey).Int64()
	if errors.Is(err, redis.Nil) {
		return 0, nil
	}
	return val, err
}

// GetRPM returns the current minute-bucket RPM count for a tenant (helpful for verification/tests).
func (rl *RedisLimiter) GetRPM(ctx context.Context, tenantID uuid.UUID) (int64, error) {
	minuteBucket := rl.nowFunc().UTC().Format("200601021504")
	tRPMKey, err := rl.MakeKey("rpm:tenant", fmt.Sprintf("%s:%s", tenantID.String(), minuteBucket))
	if err != nil {
		return 0, err
	}
	if rl.client == nil {
		rl.mu.Lock()
		defer rl.mu.Unlock()
		return rl.memRPM[tRPMKey], nil
	}
	val, err := rl.client.Get(ctx, tRPMKey).Int64()
	if errors.Is(err, redis.Nil) {
		return 0, nil
	}
	return val, err
}

// ProbeHealth checks live Redis connectivity.
func (rl *RedisLimiter) ProbeHealth(ctx context.Context) error {
	if rl.client == nil {
		if rl.failClosed {
			metrics.RedisErrorsTotal.WithLabelValues("probe").Inc()
			return fmt.Errorf("%w: redis client not configured", ErrLimiterUnavailable)
		}
		return nil
	}
	if err := rl.client.Ping(ctx).Err(); err != nil {
		metrics.RedisErrorsTotal.WithLabelValues("probe").Inc()
		return fmt.Errorf("%w: %v", ErrLimiterUnavailable, err)
	}
	return nil
}

// Close releases underlying Redis connection resources.
func (rl *RedisLimiter) Close() error {
	if rl.client != nil {
		return rl.client.Close()
	}
	return nil
}

func (rl *RedisLimiter) acquireInMemory(tRPMKey, uRPMKey, tConcKey, uConcKey string) (*SlotPermit, error) {
	rl.mu.Lock()
	defer rl.mu.Unlock()

	tRPM := rl.memRPM[tRPMKey]
	uRPM := rl.memRPM[uRPMKey]
	tConc := rl.memConc[tConcKey]
	uConc := rl.memConc[uConcKey]

	// Phase 1: Check ALL before ANY write.
	if int(tRPM) >= rl.limits.TenantRPM {
		metrics.RateLimitRejectedTotal.WithLabelValues("TENANT_RPM_EXCEEDED").Inc()
		return nil, &RejectionError{Reason: "TENANT_RPM_EXCEEDED", Current: tRPM, Limit: rl.limits.TenantRPM}
	}
	if int(uRPM) >= rl.limits.UserRPM {
		metrics.RateLimitRejectedTotal.WithLabelValues("USER_RPM_EXCEEDED").Inc()
		return nil, &RejectionError{Reason: "USER_RPM_EXCEEDED", Current: uRPM, Limit: rl.limits.UserRPM}
	}
	if int(tConc) >= rl.limits.TenantConcurrency {
		metrics.RateLimitRejectedTotal.WithLabelValues("TENANT_CONCURRENCY_EXCEEDED").Inc()
		return nil, &RejectionError{Reason: "TENANT_CONCURRENCY_EXCEEDED", Current: tConc, Limit: rl.limits.TenantConcurrency}
	}
	if int(uConc) >= rl.limits.UserConcurrency {
		metrics.RateLimitRejectedTotal.WithLabelValues("USER_CONCURRENCY_EXCEEDED").Inc()
		return nil, &RejectionError{Reason: "USER_CONCURRENCY_EXCEEDED", Current: uConc, Limit: rl.limits.UserConcurrency}
	}

	// Phase 2: Write ALL.
	rl.memRPM[tRPMKey] = tRPM + 1
	rl.memRPM[uRPMKey] = uRPM + 1
	rl.memConc[tConcKey] = tConc + 1
	rl.memConc[uConcKey] = uConc + 1

	permit := &SlotPermit{
		TenantConcKey: tConcKey,
		UserConcKey:   uConcKey,
		TenantRPM:     tRPM + 1,
		TenantConc:    tConc + 1,
	}
	permit.releaseFn = func(_ context.Context) error {
		rl.mu.Lock()
		defer rl.mu.Unlock()
		if rl.memConc[tConcKey] > 0 {
			rl.memConc[tConcKey]--
		}
		if rl.memConc[uConcKey] > 0 {
			rl.memConc[uConcKey]--
		}
		return nil
	}
	return permit, nil
}

func toInt64(v any) int64 {
	switch n := v.(type) {
	case int64:
		return n
	case int:
		return int64(n)
	case float64:
		return int64(n)
	default:
		return 0
	}
}
