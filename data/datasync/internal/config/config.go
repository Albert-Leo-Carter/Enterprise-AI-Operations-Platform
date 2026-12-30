package config

import (
	"fmt"
	"os"
	"strconv"
	"strings"
	"time"
)

// Config holds runtime configuration for eaop-datasync-api.
type Config struct {
	ServiceName string
	AppEnv      string
	ListenAddr  string

	DatabaseURL          string
	DBMaxConns           int32
	DBMinConns           int32
	DBMaxConnLifetime    time.Duration
	DBHealthCheckPeriod  time.Duration

	RedisURL             string
	RedisKeyPrefix       string
	RedisLockTTL         time.Duration
	RedisFailClosed      bool

	IAMJWKSURL           string
	IAMIssuer            string
	IAMAudience          string
	JWKSCacheTTL         time.Duration
	JWKSRefreshCooldown  time.Duration

	CredentialKeyBase64  string
	CredentialLegacyKeys []string

	DefaultMaxPayloadBytes int64
	DefaultTimeout         time.Duration
	AllowLoopbackInDev     bool
}

// LoadFromEnv loads configuration from environment variables with safe EAOP defaults.
func LoadFromEnv() Config {
	port := getEnv("DATASYNC_PORT", "8111")
	listenAddr := getEnv("DATASYNC_LISTEN_ADDR", ":"+port)

	prefix := getEnv("DATASYNC_REDIS_PREFIX", "eaop:datasync:")
	if !strings.HasSuffix(prefix, ":") {
		prefix += ":"
	}

	var legacyKeys []string
	if raw := strings.TrimSpace(os.Getenv("DATASYNC_CREDENTIAL_LEGACY_KEYS")); raw != "" {
		for _, k := range strings.Split(raw, ",") {
			if trimmed := strings.TrimSpace(k); trimmed != "" {
				legacyKeys = append(legacyKeys, trimmed)
			}
		}
	}

	return Config{
		ServiceName:            "eaop-datasync-api",
		AppEnv:                 strings.ToLower(getEnv("APP_ENV", "production")),
		ListenAddr:             listenAddr,
		DatabaseURL:            os.Getenv("DATABASE_URL"),
		DBMaxConns:             int32(getEnvInt("DATASYNC_DB_MAX_CONNS", 20)),
		DBMinConns:             int32(getEnvInt("DATASYNC_DB_MIN_CONNS", 2)),
		DBMaxConnLifetime:      time.Duration(getEnvInt("DATASYNC_DB_MAX_CONN_LIFETIME_SECONDS", 1800)) * time.Second,
		DBHealthCheckPeriod:    30 * time.Second,
		RedisURL:               os.Getenv("REDIS_URL"),
		RedisKeyPrefix:         prefix,
		RedisLockTTL:           time.Duration(getEnvInt("DATASYNC_REDIS_LOCK_TTL_SECONDS", 60)) * time.Second,
		RedisFailClosed:        getEnvBool("DATASYNC_REDIS_FAIL_CLOSED", true),
		IAMJWKSURL:             getEnv("IAM_JWKS_URL", "http://127.0.0.1:8090/.well-known/jwks.json"),
		IAMIssuer:              getEnv("IAM_ISSUER", "eaop-iam"),
		IAMAudience:            getEnv("IAM_AUDIENCE", "eaop-datasync"),
		JWKSCacheTTL:           time.Duration(getEnvInt("IAM_JWKS_CACHE_TTL_SECONDS", 300)) * time.Second,
		JWKSRefreshCooldown:    time.Duration(getEnvInt("IAM_JWKS_REFRESH_COOLDOWN_SECONDS", 15)) * time.Second,
		CredentialKeyBase64:    os.Getenv("DATASYNC_CREDENTIAL_KEY"),
		CredentialLegacyKeys:   legacyKeys,
		DefaultMaxPayloadBytes: int64(getEnvInt("DATASYNC_DEFAULT_MAX_PAYLOAD_BYTES", 10*1024*1024)),
		DefaultTimeout:         time.Duration(getEnvInt("DATASYNC_DEFAULT_TIMEOUT_SECONDS", 60)) * time.Second,
		AllowLoopbackInDev:     getEnvBool("DATASYNC_ALLOW_LOOPBACK_IN_DEV", false),
	}
}

// IsDev returns true only when APP_ENV is explicitly "dev" or "development".
func (c Config) IsDev() bool {
	return c.AppEnv == "dev" || c.AppEnv == "development"
}

// Validate checks critical runtime invariants before boot.
func (c Config) Validate() error {
	if !strings.HasPrefix(c.RedisKeyPrefix, "eaop:datasync:") {
		return fmt.Errorf("DATASYNC_REDIS_PREFIX must start with 'eaop:datasync:', got %q", c.RedisKeyPrefix)
	}
	if !c.IsDev() && !c.RedisFailClosed {
		return fmt.Errorf("DATASYNC_REDIS_FAIL_CLOSED cannot be disabled outside dev environment")
	}
	return nil
}

func getEnv(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func getEnvInt(key string, fallback int) int {
	v := strings.TrimSpace(os.Getenv(key))
	if v == "" {
		return fallback
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		return fallback
	}
	return n
}

func getEnvBool(key string, fallback bool) bool {
	v := strings.TrimSpace(strings.ToLower(os.Getenv(key)))
	if v == "" {
		return fallback
	}
	switch v {
	case "1", "true", "yes", "on":
		return true
	case "0", "false", "no", "off":
		return false
	default:
		return fallback
	}
}
