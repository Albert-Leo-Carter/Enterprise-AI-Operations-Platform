package config

import (
	"os"
	"strconv"
	"strings"
	"time"
)

// Config holds runtime configuration for eaop-modelgate-proxy.
type Config struct {
	Port                         string
	UpstreamURL                  string
	AllowedUpstreamHosts         []string
	UpstreamHealthPath           string
	RequireUpstreamReady         bool
	IAMJWKSURL                   string
	IAMIssuer                    string
	IAMAudience                  string
	JWKSRefreshTTL               time.Duration
	RedisURL                     string
	RedisKeyPrefix               string
	RedisFailClosed              bool
	TenantRPMLimit               int
	UserRPMLimit                 int
	TenantConcurrencyLimit       int
	UserConcurrencyLimit         int
	ConcurrencySlotTTL           time.Duration
	MaxBodyBytes                 int64
	UpstreamResponseHeaderTimeout time.Duration
	CBFailureThreshold           int
	CBResetTimeout               time.Duration
	CBHalfOpenProbes             int
}

// LoadFromEnv loads Config from environment variables with safe EAOP defaults.
func LoadFromEnv() Config {
	return Config{
		Port:                          envStr("MODELGATE_PORT", "8112"),
		UpstreamURL:                   envStr("MODELGATE_UPSTREAM_URL", "http://eaop-ai-gateway:8003"),
		AllowedUpstreamHosts:          envCSV("MODELGATE_ALLOWED_UPSTREAM_HOSTS", "eaop-ai-gateway"),
		UpstreamHealthPath:            envStr("MODELGATE_UPSTREAM_HEALTH_PATH", "/health/ready"),
		RequireUpstreamReady:          envBool("MODELGATE_REQUIRE_UPSTREAM_READY", true),
		IAMJWKSURL:                    envStr("MODELGATE_IAM_JWKS_URL", "http://eaop-iam:8001/.well-known/jwks.json"),
		IAMIssuer:                     envStr("MODELGATE_IAM_ISSUER", "eaop-iam"),
		IAMAudience:                   envStr("MODELGATE_IAM_AUDIENCE", "eaop-platform"),
		JWKSRefreshTTL:                time.Duration(envInt("MODELGATE_JWKS_REFRESH_TTL_SECONDS", 300)) * time.Second,
		RedisURL:                      envStr("MODELGATE_REDIS_URL", ""),
		RedisKeyPrefix:                envStr("MODELGATE_REDIS_KEY_PREFIX", "eaop:modelgate:"),
		RedisFailClosed:               envBool("MODELGATE_REDIS_FAIL_CLOSED", true),
		TenantRPMLimit:                envInt("MODELGATE_TENANT_RPM_LIMIT", 600),
		UserRPMLimit:                  envInt("MODELGATE_USER_RPM_LIMIT", 120),
		TenantConcurrencyLimit:        envInt("MODELGATE_TENANT_CONCURRENCY_LIMIT", 64),
		UserConcurrencyLimit:          envInt("MODELGATE_USER_CONCURRENCY_LIMIT", 16),
		ConcurrencySlotTTL:            time.Duration(envInt("MODELGATE_CONCURRENCY_SLOT_TTL_SECONDS", 600)) * time.Second,
		MaxBodyBytes:                  envInt64("MODELGATE_MAX_BODY_BYTES", 2*1024*1024),
		UpstreamResponseHeaderTimeout: time.Duration(envInt("MODELGATE_UPSTREAM_RESPONSE_HEADER_TIMEOUT_SECONDS", 60)) * time.Second,
		CBFailureThreshold:            envInt("MODELGATE_CB_FAILURE_THRESHOLD", 5),
		CBResetTimeout:                time.Duration(envInt("MODELGATE_CB_RESET_TIMEOUT_SECONDS", 30)) * time.Second,
		CBHalfOpenProbes:              envInt("MODELGATE_CB_HALF_OPEN_PROBES", 2),
	}
}

func envStr(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func envInt(key string, fallback int) int {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return fallback
	}
	n, err := strconv.Atoi(raw)
	if err != nil || n <= 0 {
		return fallback
	}
	return n
}

func envInt64(key string, fallback int64) int64 {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return fallback
	}
	n, err := strconv.ParseInt(raw, 10, 64)
	if err != nil || n <= 0 {
		return fallback
	}
	return n
}

func envBool(key string, fallback bool) bool {
	raw := strings.TrimSpace(strings.ToLower(os.Getenv(key)))
	if raw == "" {
		return fallback
	}
	switch raw {
	case "1", "true", "yes", "on":
		return true
	case "0", "false", "no", "off":
		return false
	default:
		return fallback
	}
}

func envCSV(key, fallback string) []string {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		raw = fallback
	}
	if raw == "" {
		return nil
	}
	parts := strings.Split(raw, ",")
	out := make([]string, 0, len(parts))
	for _, p := range parts {
		if trimmed := strings.TrimSpace(p); trimmed != "" {
			out = append(out, trimmed)
		}
	}
	return out
}
